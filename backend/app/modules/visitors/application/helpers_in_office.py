"""The office keeps the list of daily help. A flat that has the app decides for itself."""

import enum
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import exists, select, tuple_

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import FieldError, Invalid
from app.core.paging import id_from_cursor, key_from_cursor
from app.core.records import get_row, touch
from app.modules.access.public import names_of
from app.modules.notifications.public import NewMessage, tell_members
from app.modules.people.public import accounts_of_parties
from app.modules.property.public import households_now
from app.modules.society.public import current_unit
from app.modules.visitors.application.common import READ_LOG, NotNow, Place, audit, places_of
from app.modules.visitors.application.helpers import (
    LINK,
    HelperEnded,
    close_link,
    helpers_inside,
    is_inside,
    link_flat,
    matching,
    new_helper,
    open_links,
)
from app.modules.visitors.application.in_office import SHOWN_FOR
from app.modules.visitors.domain.helpers import OPEN_LINKS, HelperKind, LinkStatus
from app.modules.visitors.infrastructure.helper_tables import Helper, HelperFlat, HelperStay
from app.modules.visitors.infrastructure.tables import Gate
from app.shared.labels import sort_key
from app.shared.pagination import Page, encode_cursor, encode_key_cursor

MANAGE_HELPERS = "visitors.helper.manage"


class HelperShow(enum.StrEnum):
    CURRENT = "current"
    INSIDE = "inside"
    # Whom the office took off the list.
    ENDED = "ended"


@dataclass(frozen=True)
class OfficeHelper:
    row: Helper
    flats: Sequence[tuple[HelperFlat, Place]]
    stay: HelperStay | None
    added_by: str | None


def list_helpers(
    uow: SocietyUnitOfWork,
    clock: Clock,
    show: HelperShow,
    search: str | None,
    *,
    limit: int,
    cursor: str | None = None,
) -> Page[OfficeHelper]:
    uow.authorise(MANAGE_HELPERS)
    query = select(Helper).where(Helper.society_id == uow.society_id)
    if show is HelperShow.INSIDE:
        query = query.where(
            exists().where(
                HelperStay.society_id == Helper.society_id,
                HelperStay.helper_id == Helper.id,
                is_inside(),
            )
        )
    else:
        ended = show is HelperShow.ENDED
        query = query.where(Helper.ended_at.is_not(None) if ended else Helper.ended_at.is_(None))
    if search:
        query = query.where(matching(uow, search))
    if cursor is not None:
        query = query.where(tuple_(Helper.sort_key, Helper.id) > key_from_cursor(cursor))
    rows = uow.session.scalars(query.order_by(Helper.sort_key, Helper.id).limit(limit + 1)).all()
    page = rows[:limit]
    last = page[-1] if len(rows) > limit else None
    return Page(
        _described(uow, clock, page), encode_key_cursor(last.sort_key, last.id) if last else None
    )


def _described(uow: SocietyUnitOfWork, clock: Clock, rows: Sequence[Helper]) -> list[OfficeHelper]:
    ids = [row.id for row in rows]
    links = [link for link, _ in open_links(uow, clock, ids, OPEN_LINKS)]
    places = places_of(uow, clock, links)
    flats = defaultdict(list)
    for link in links:
        flats[link.helper_id].append((link, places[link.id]))
    inside, people = helpers_inside(uow, ids), names_of(uow, {row.created_by for row in rows})
    return [
        OfficeHelper(
            row,
            flats[row.id],
            inside.get(row.id),
            people.get(row.created_by) if row.created_by else None,
        )
        for row in rows
    ]


def add_helper(uow: SocietyUnitOfWork, clock: Clock, name: str, kind: HelperKind) -> OfficeHelper:
    uow.authorise(MANAGE_HELPERS)
    row = new_helper(uow, clock, name, kind)
    audit(uow, clock, "helper.added", row.id)
    return _described(uow, clock, [row])[0]


def _helper(uow: SocietyUnitOfWork, helper_id: uuid.UUID) -> Helper:
    uow.authorise(MANAGE_HELPERS)
    row = get_row(uow, Helper, helper_id, lock=True)
    if row.ended_at is not None:
        raise HelperEnded
    return row


def change_helper(
    uow: SocietyUnitOfWork,
    clock: Clock,
    helper_id: uuid.UUID,
    based_on: int,
    name: str,
    kind: HelperKind,
) -> OfficeHelper:
    row = _helper(uow, helper_id)
    touch(uow, clock, row, based_on)
    row.name, row.sort_key, row.kind = name, sort_key(name), kind
    uow.session.flush()
    audit(uow, clock, "helper.changed", row.id)
    return _described(uow, clock, [row])[0]


def end_helper(
    uow: SocietyUnitOfWork, clock: Clock, helper_id: uuid.UUID, reason: str
) -> OfficeHelper:
    """The society does not want this person in any more. No flat can change that."""
    row = _helper(uow, helper_id)
    links = open_links(uow, clock, [row.id])
    people = {person for _, home in links for person in home.people}
    for link in uow.session.scalars(
        select(HelperFlat)
        .where(
            HelperFlat.society_id == uow.society_id,
            HelperFlat.helper_id == row.id,
            HelperFlat.ended_at.is_(None),
        )
        .with_for_update()
    ).all():
        close_link(uow, clock, link)
    touch(uow, clock, row, row.version)
    row.ended_at, row.ended_reason = clock.now(), reason
    uow.session.flush()
    # The reason stays in the office. It may be about somebody's good name.
    message = NewMessage("visitors.helper_ended", {"who": row.name}, "visitors.helper", row.id)
    tell_members(uow, clock, message, accounts_of_parties(uow, people))
    audit(uow, clock, "helper.ended", row.id, reason)
    return _described(uow, clock, [row])[0]


def add_flat(
    uow: SocietyUnitOfWork,
    clock: Clock,
    helper_id: uuid.UUID,
    unit_id: uuid.UUID,
    occupancy_id: uuid.UUID | None,
) -> OfficeHelper:
    """Asks the household. Where nobody has the app, the word of the office has to do."""
    row = _helper(uow, helper_id)
    current_unit(uow, unit_id)
    homes = households_now(uow, clock, unit_ids=[unit_id])
    if occupancy_id is not None:
        homes = [home for home in homes if home.occupancy_id == occupancy_id]
    if not homes:
        raise Invalid(
            fields=[FieldError("body.unit_id", "nobody_lives_there", "Nobody lives there")]
        )
    if len(homes) > 1:
        raise Invalid(
            fields=[FieldError("body.occupancy_id", "choose_household", "Which household?")]
        )
    accounts = accounts_of_parties(uow, homes[0].people)
    status = LinkStatus.PROPOSED if accounts else LinkStatus.ACTIVE
    link = link_flat(uow, clock, row, homes[0], status)
    if accounts:
        values = {"who": row.name, "flat": places_of(uow, clock, [link])[link.id].unit_label}
        message = NewMessage("visitors.helper_proposed", values, LINK, link.id)
        tell_members(uow, clock, message, accounts)
    audit(uow, clock, "helper.flat_added", row.id)
    return _described(uow, clock, [row])[0]


def remove_flat(uow: SocietyUnitOfWork, clock: Clock, link_id: uuid.UUID) -> OfficeHelper:
    """For a flat without the app, or when something was written down by mistake."""
    uow.authorise(MANAGE_HELPERS)
    # The helper is locked before the flat, as everywhere.
    row = _helper(uow, get_row(uow, HelperFlat, link_id).helper_id)
    link = get_row(uow, HelperFlat, link_id, lock=True)
    if link.ended_at is not None:
        raise NotNow
    close_link(uow, clock, link)
    uow.session.flush()
    audit(uow, clock, "helper.flat_removed", row.id)
    return _described(uow, clock, [row])[0]


@dataclass(frozen=True)
class OfficeStay:
    row: HelperStay
    gate: str | None


def list_stays(
    uow: SocietyUnitOfWork,
    clock: Clock,
    helper_id: uuid.UUID,
    *,
    limit: int,
    cursor: str | None = None,
) -> Page[OfficeStay]:
    """When somebody came in the last 90 days. Each look is recorded, as with visitors."""
    uow.authorise(READ_LOG)
    helper = get_row(uow, Helper, helper_id)
    query = select(HelperStay).where(
        HelperStay.society_id == uow.society_id,
        HelperStay.helper_id == helper.id,
        HelperStay.entered_at > clock.now() - SHOWN_FOR,
    )
    if cursor is not None:
        query = query.where(HelperStay.id < id_from_cursor(cursor))
    else:
        audit(uow, clock, "helper.attendance_read", helper.id)
    rows = uow.session.scalars(query.order_by(HelperStay.id.desc()).limit(limit + 1)).all()
    page = rows[:limit]
    gates = {
        gate.id: gate.name
        for gate in uow.session.execute(
            select(Gate.id, Gate.name).where(
                Gate.society_id == uow.society_id,
                Gate.id.in_({row.gate_id for row in page if row.gate_id}),
            )
        )
    }
    return Page(
        [OfficeStay(row, gates.get(row.gate_id) if row.gate_id else None) for row in page],
        encode_cursor(page[-1].id) if len(rows) > limit else None,
    )
