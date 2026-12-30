"""Daily help: what the gate, the households and the office share, and what a guard does."""

import secrets
import uuid
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy import ColumnElement, exists, or_, select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict
from app.core.fields import contains
from app.core.records import created, get_row, touch
from app.modules.notifications.public import NewMessage, tell_members, withdraw_messages
from app.modules.people.public import accounts_of_parties
from app.modules.property.public import HouseholdNow, households_now
from app.modules.society.public import UnitFilter, find_units
from app.modules.visitors.application.common import (
    RECORD,
    SHIFT,
    NotNow,
    Place,
    places_of,
    require_gate,
)
from app.modules.visitors.domain.helpers import (
    HelperKind,
    LinkStatus,
    clock_time,
    exit_was_missed,
)
from app.modules.visitors.infrastructure.helper_tables import Helper, HelperFlat, HelperStay
from app.shared.labels import sort_key

STAY = "visitors.helper_stay"
LINK = "visitors.helper_flat"
# How many a guard is shown at once. The others are found by name, number or flat.
SHOWN = 40


class HelperNotExpected(Conflict):
    code = "visitors.helper_not_expected"
    title = "No flat expects this person any more"


class HelperKnown(Conflict):
    code = "visitors.helper_known"
    title = "This person is on the list of this flat already"


class HelperEnded(Conflict):
    code = "visitors.helper_ended"
    title = "The office took this person off the list"


# Shared


def new_helper(uow: SocietyUnitOfWork, clock: Clock, name: str, kind: HelperKind) -> Helper:
    uow.lock("visitors.helper")
    number = _new_number()
    while uow.session.scalar(
        select(Helper.id).where(Helper.society_id == uow.society_id, Helper.number == number)
    ):
        number = _new_number()
    row = Helper(
        **created(uow, clock), number=number, name=name, sort_key=sort_key(name), kind=kind
    )
    uow.session.add(row)
    uow.session.flush()
    return row


def _new_number() -> str:
    # The first digit is never 0, because people leave it out.
    return str(10_000 + secrets.randbelow(90_000))


def link_flat(
    uow: SocietyUnitOfWork,
    clock: Clock,
    helper: Helper,
    home: HouseholdNow,
    status: LinkStatus,
) -> HelperFlat:
    """The caller holds the lock on the helper."""
    if helper.ended_at is not None:
        raise HelperEnded
    known = select(HelperFlat.id).where(
        HelperFlat.society_id == uow.society_id,
        HelperFlat.helper_id == helper.id,
        HelperFlat.occupancy_id == home.occupancy_id,
        HelperFlat.ended_at.is_(None),
    )
    if uow.session.scalar(known) is not None:
        raise HelperKnown
    row = HelperFlat(
        **created(uow, clock),
        helper_id=helper.id,
        unit_id=home.unit_id,
        occupancy_id=home.occupancy_id,
        status=status,
        tell=True,
        started_at=clock.now() if status is LinkStatus.ACTIVE else None,
    )
    uow.session.add(row)
    uow.session.flush()
    return row


def close_link(uow: SocietyUnitOfWork, clock: Clock, link: HelperFlat) -> None:
    touch(uow, clock, link, link.version)
    link.status = LinkStatus.ENDED if link.started_at else LinkStatus.DECLINED
    link.ended_at = clock.now()
    # The question about it is settled.
    withdraw_messages(uow, clock, LINK, link.id)


def open_links(
    uow: SocietyUnitOfWork,
    clock: Clock,
    helper_ids: Collection[uuid.UUID],
    statuses: Collection[LinkStatus] = (LinkStatus.ACTIVE,),
) -> list[tuple[HelperFlat, HouseholdNow]]:
    """With the household, and without those that have moved out."""
    rows = uow.session.scalars(
        select(HelperFlat)
        .where(
            HelperFlat.society_id == uow.society_id,
            HelperFlat.helper_id.in_(helper_ids),
            HelperFlat.status.in_(statuses),
        )
        .order_by(HelperFlat.id)
    ).all()
    homes = {
        home.occupancy_id: home
        for home in households_now(uow, clock, occupancy_ids={row.occupancy_id for row in rows})
    }
    return [(row, homes[row.occupancy_id]) for row in rows if row.occupancy_id in homes]


def is_inside() -> ColumnElement[bool]:
    return HelperStay.left_at.is_(None) & HelperStay.exit_missed.is_(False)


def helpers_inside(
    uow: SocietyUnitOfWork, helper_ids: Collection[uuid.UUID]
) -> Mapping[uuid.UUID, HelperStay]:
    return {
        row.helper_id: row
        for row in uow.session.scalars(
            select(HelperStay).where(
                HelperStay.society_id == uow.society_id,
                HelperStay.helper_id.in_(helper_ids),
                is_inside(),
            )
        )
    }


def matching(uow: SocietyUnitOfWork, search: str) -> ColumnElement[bool]:
    """By name, number or flat."""
    units = [unit.id for unit in find_units(uow, UnitFilter(search=search), limit=30).items]
    return or_(
        Helper.number == search,
        Helper.name.ilike(contains(search)),
        exists().where(
            HelperFlat.society_id == Helper.society_id,
            HelperFlat.helper_id == Helper.id,
            HelperFlat.ended_at.is_(None),
            HelperFlat.unit_id.in_(units),
        ),
    )


# The gate


@dataclass(frozen=True)
class HelperAtGate:
    row: Helper
    flats: Sequence[Place]
    # The stay of now, or one that ended in this shift.
    stay: HelperStay | None


@dataclass(frozen=True)
class HelperBoard:
    inside: Sequence[HelperAtGate]
    others: Sequence[HelperAtGate]
    # There are others that only a search finds.
    more: bool


def read_helper_board(uow: SocietyUnitOfWork, clock: Clock, search: str | None) -> HelperBoard:
    uow.authorise(RECORD)
    query = select(Helper).where(Helper.society_id == uow.society_id)
    if search:
        query = query.where(matching(uow, search))
    stays = exists().where(
        HelperStay.society_id == Helper.society_id, HelperStay.helper_id == Helper.id, is_inside()
    )
    works = exists().where(
        HelperFlat.society_id == Helper.society_id,
        HelperFlat.helper_id == Helper.id,
        HelperFlat.status == LinkStatus.ACTIVE,
    )
    in_order = (Helper.sort_key, Helper.id)
    inside = uow.session.scalars(query.where(stays).order_by(*in_order).limit(300)).all()
    others = uow.session.scalars(
        query.where(Helper.ended_at.is_(None), works, ~stays).order_by(*in_order).limit(SHOWN + 1)
    ).all()
    found = {one.row.id: one for one in _at_gate(uow, clock, [*inside, *others[:SHOWN]])}
    return HelperBoard(
        [found[row.id] for row in inside],
        # Without those whose only household has moved out.
        [found[row.id] for row in others[:SHOWN] if found[row.id].flats],
        len(others) > SHOWN,
    )


def _at_gate(uow: SocietyUnitOfWork, clock: Clock, helpers: Sequence[Helper]) -> list[HelperAtGate]:
    ids = [row.id for row in helpers]
    links = [link for link, _ in open_links(uow, clock, ids)]
    places = places_of(uow, clock, links)
    flats = defaultdict(list)
    for link in links:
        flats[link.helper_id].append(places[link.id])
    latest = uow.session.scalars(
        select(HelperStay)
        .where(
            HelperStay.society_id == uow.society_id,
            HelperStay.helper_id.in_(ids),
            or_(is_inside(), HelperStay.left_at > clock.now() - SHIFT),
        )
        .order_by(HelperStay.entered_at)
    ).all()
    # The last one of each helper stays in the dictionary.
    stays = {stay.helper_id: stay for stay in latest}
    return [HelperAtGate(row, flats[row.id], stays.get(row.id)) for row in helpers]


def let_helper_in(
    uow: SocietyUnitOfWork, clock: Clock, helper_id: uuid.UUID, gate_id: uuid.UUID | None
) -> HelperAtGate:
    uow.authorise(RECORD)
    require_gate(uow, gate_id)
    helper = get_row(uow, Helper, helper_id, lock=True)
    links = open_links(uow, clock, [helper.id]) if helper.ended_at is None else []
    if not links:
        raise HelperNotExpected
    now, before = clock.now(), helpers_inside(uow, [helper.id]).get(helper.id)
    if before is not None:
        if not exit_was_missed(before.entered_at, now):
            return _at_gate(uow, clock, [helper])[0]
        touch(uow, clock, before, before.version)
        before.exit_missed = True
        withdraw_messages(uow, clock, STAY, before.id)
        uow.session.flush()
    stay = HelperStay(
        **created(uow, clock),
        helper_id=helper.id,
        gate_id=gate_id,
        entered_at=now,
        exit_missed=False,
    )
    uow.session.add(stay)
    uow.session.flush()
    people = {person for link, home in links if link.tell for person in home.people}
    # Everybody gets the same words, so no flat learns for whom else the helper works.
    values = {"who": helper.name, "time": clock_time(now)}
    message = NewMessage("visitors.helper_came", values, STAY, stay.id)
    tell_members(uow, clock, message, accounts_of_parties(uow, people))
    return _at_gate(uow, clock, [helper])[0]


def let_helper_out(
    uow: SocietyUnitOfWork, clock: Clock, helper_id: uuid.UUID, *, seen: bool
) -> HelperAtGate:
    """Also for somebody whom no flat expects any more. `seen` is false when they left earlier
    and nobody wrote it down, so that no wrong time gets into the attendance."""
    uow.authorise(RECORD)
    helper = get_row(uow, Helper, helper_id, lock=True)
    stay = helpers_inside(uow, [helper.id]).get(helper.id)
    if stay is not None:
        touch(uow, clock, stay, stay.version)
        if seen:
            stay.left_at = clock.now()
        else:
            stay.exit_missed = True
        withdraw_messages(uow, clock, STAY, stay.id)
        uow.session.flush()
    found = _at_gate(uow, clock, [helper])[0]
    if stay is None and found.stay is None:
        raise NotNow
    return found
