"""What a household does about its daily help. It never learns for whom else a helper works."""

import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.dialects.postgresql import distinct_on

from app.core.access import Scope
from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, NotFound
from app.core.records import get_row, touch
from app.modules.notifications.public import withdraw_messages
from app.modules.property.public import HouseholdNow, households_now, my_occupancies
from app.modules.society.public import known_units
from app.modules.visitors.application.common import AT_HOME, READ_OWN, NotNow
from app.modules.visitors.application.helpers import (
    LINK,
    HelperEnded,
    HelperKnown,
    close_link,
    link_flat,
    new_helper,
)
from app.modules.visitors.domain.helpers import HelperKind, LinkStatus, month_of
from app.modules.visitors.infrastructure.helper_tables import Helper, HelperFlat, HelperStay
from app.shared.dates import INDIA, india_date
from app.shared.labels import sort_key

MOST_HELPERS = 20
# Long enough to look the last month up when the wages are paid.
STILL_SHOWN = timedelta(days=60)


class TooManyHelpers(Conflict):
    code = "visitors.too_many_helpers"
    title = "Your home has many helpers already. Remove one first"


@dataclass(frozen=True)
class HelperHome:
    occupancy_id: uuid.UUID
    unit_label: str


@dataclass(frozen=True)
class MyHelper:
    link: HelperFlat
    helper: Helper
    unit_label: str
    # The last time they came for this household, which may be now.
    latest: HelperStay | None


@dataclass(frozen=True)
class MyHelpers:
    homes: Sequence[HelperHome]
    helpers: Sequence[MyHelper]


def _in_time() -> tuple[ColumnElement[bool], ...]:
    """A household sees only what happened while the helper worked for it."""
    return (
        HelperStay.entered_at >= HelperFlat.started_at,
        or_(HelperFlat.ended_at.is_(None), HelperStay.entered_at < HelperFlat.ended_at),
    )


def read_my_helpers(uow: SocietyUnitOfWork, clock: Clock) -> MyHelpers:
    uow.authorise(READ_OWN)
    homes = households_now(uow, clock, occupancy_ids=my_occupancies(uow, clock, AT_HOME))
    units = known_units(uow, {home.unit_id for home in homes})
    labels = {home.occupancy_id: units[home.unit_id].label for home in homes}
    rows = uow.session.execute(
        select(HelperFlat, Helper)
        .join(
            Helper,
            (Helper.society_id == HelperFlat.society_id) & (Helper.id == HelperFlat.helper_id),
        )
        .where(
            HelperFlat.society_id == uow.society_id,
            HelperFlat.occupancy_id.in_(labels),
            HelperFlat.status != LinkStatus.DECLINED,
            or_(HelperFlat.ended_at.is_(None), HelperFlat.ended_at > clock.now() - STILL_SHOWN),
        )
        .order_by(Helper.sort_key, HelperFlat.id)
    ).all()
    latest = _latest(uow, [link.id for link, _ in rows])
    return MyHelpers(
        [HelperHome(home.occupancy_id, labels[home.occupancy_id]) for home in homes],
        [
            MyHelper(link, helper, labels[link.occupancy_id], latest.get(link.id))
            for link, helper in rows
        ],
    )


def _latest(
    uow: SocietyUnitOfWork, link_ids: Sequence[uuid.UUID]
) -> Mapping[uuid.UUID, HelperStay]:
    rows = uow.session.execute(
        select(HelperFlat.id, HelperStay)
        .join(
            HelperStay,
            (HelperStay.society_id == HelperFlat.society_id)
            & (HelperStay.helper_id == HelperFlat.helper_id),
        )
        .where(HelperFlat.society_id == uow.society_id, HelperFlat.id.in_(link_ids), *_in_time())
        .ext(distinct_on(HelperFlat.id))
        .order_by(HelperFlat.id, HelperStay.entered_at.desc())
    )
    return {row[0]: row[1] for row in rows}


def _my_home(uow: SocietyUnitOfWork, clock: Clock, occupancy_id: uuid.UUID) -> HouseholdNow:
    uow.authorise(AT_HOME, Scope("occupancy", occupancy_id))
    homes = households_now(uow, clock, occupancy_ids=[occupancy_id])
    if not homes:
        raise NotFound
    uow.lock(f"visitors.helpers:{occupancy_id}")
    count = uow.session.scalar(
        select(func.count())
        .select_from(HelperFlat)
        .where(
            HelperFlat.society_id == uow.society_id,
            HelperFlat.occupancy_id == occupancy_id,
            HelperFlat.ended_at.is_(None),
        )
    )
    if (count or 0) >= MOST_HELPERS:
        raise TooManyHelpers
    return homes[0]


def add_my_helper(
    uow: SocietyUnitOfWork, clock: Clock, occupancy_id: uuid.UUID, name: str, kind: HelperKind
) -> MyHelper:
    """Somebody who is new in the society. They get a number, which other flats can use."""
    home = _my_home(uow, clock, occupancy_id)
    same = (
        select(Helper.id)
        .join(
            HelperFlat,
            (HelperFlat.society_id == Helper.society_id) & (HelperFlat.helper_id == Helper.id),
        )
        .where(
            Helper.society_id == uow.society_id,
            Helper.sort_key == sort_key(name),
            Helper.kind == kind,
            HelperFlat.occupancy_id == occupancy_id,
            HelperFlat.ended_at.is_(None),
        )
    )
    if uow.session.scalar(same.limit(1)) is not None:
        raise HelperKnown
    helper = new_helper(uow, clock, name, kind)
    return _mine(uow, link_flat(uow, clock, helper, home, LinkStatus.ACTIVE), helper)


def find_by_number(uow: SocietyUnitOfWork, number: str) -> Helper:
    """So that somebody who joins a helper can see that it is the right one."""
    uow.authorise(READ_OWN)
    row = uow.session.scalar(
        select(Helper).where(Helper.society_id == uow.society_id, Helper.number == number)
    )
    if row is None:
        raise NotFound
    if row.ended_at is not None:
        raise HelperEnded
    return row


def join_helper(
    uow: SocietyUnitOfWork, clock: Clock, occupancy_id: uuid.UUID, number: str
) -> MyHelper:
    """Somebody who works for another flat already. That flat does not learn of it."""
    home = _my_home(uow, clock, occupancy_id)
    helper = get_row(uow, Helper, find_by_number(uow, number).id, lock=True)
    proposed = uow.session.scalar(
        select(HelperFlat).where(
            HelperFlat.society_id == uow.society_id,
            HelperFlat.helper_id == helper.id,
            HelperFlat.occupancy_id == occupancy_id,
            HelperFlat.status == LinkStatus.PROPOSED,
        )
    )
    if proposed is not None and helper.ended_at is None:
        # The office was faster. This is the answer to its question.
        _begin(uow, clock, proposed)
        return _mine(uow, proposed, helper)
    return _mine(uow, link_flat(uow, clock, helper, home, LinkStatus.ACTIVE), helper)


def _begin(uow: SocietyUnitOfWork, clock: Clock, link: HelperFlat) -> None:
    touch(uow, clock, link, link.version)
    link.status, link.started_at = LinkStatus.ACTIVE, clock.now()
    uow.session.flush()
    withdraw_messages(uow, clock, LINK, link.id)


def _mine(uow: SocietyUnitOfWork, link: HelperFlat, helper: Helper) -> MyHelper:
    unit = known_units(uow, {link.unit_id})[link.unit_id]
    return MyHelper(link, helper, unit.label, _latest(uow, [link.id]).get(link.id))


def _my_link(
    uow: SocietyUnitOfWork, permission: str, link_id: uuid.UUID, *, lock: bool = True
) -> HelperFlat:
    query = select(HelperFlat).where(
        HelperFlat.society_id == uow.society_id, HelperFlat.id == link_id
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    row = uow.session.scalar(query)
    # An unknown one is refused like that of somebody else.
    uow.authorise(permission, Scope("occupancy", row.occupancy_id if row else link_id))
    if row is None:
        raise NotFound
    return row


def answer_proposal(
    uow: SocietyUnitOfWork, clock: Clock, link_id: uuid.UUID, *, works_here: bool
) -> None:
    """The office wrote a helper down for this flat. Until somebody says yes, it opens nothing."""
    link = _my_link(uow, AT_HOME, link_id)
    if link.status != LinkStatus.PROPOSED:
        raise NotNow
    if works_here:
        _begin(uow, clock, link)
    else:
        close_link(uow, clock, link)


def choose_messages(
    uow: SocietyUnitOfWork, clock: Clock, link_id: uuid.UUID, *, tell: bool
) -> None:
    link = _my_link(uow, AT_HOME, link_id)
    if link.status != LinkStatus.ACTIVE:
        raise NotNow
    if link.tell != tell:
        touch(uow, clock, link, link.version)
        link.tell = tell


def stop_helper(uow: SocietyUnitOfWork, clock: Clock, link_id: uuid.UUID) -> None:
    """From now on this flat is no reason to let them in. Other flats are not touched."""
    link = _my_link(uow, AT_HOME, link_id)
    if link.status != LinkStatus.ACTIVE:
        raise NotNow
    close_link(uow, clock, link)


# Attendance


@dataclass(frozen=True)
class HelperDay:
    day: date
    stays: Sequence[HelperStay]


@dataclass(frozen=True)
class HelperMonth:
    mine: MyHelper
    days: Sequence[HelperDay]


def read_month(uow: SocietyUnitOfWork, link_id: uuid.UUID, month: str) -> HelperMonth:
    """The days on which the helper came. A stay belongs to the day on which it began."""
    link = _my_link(uow, AT_HOME, link_id, lock=False)
    first, after = (datetime.combine(day, time(), INDIA) for day in month_of(month))
    rows = uow.session.scalars(
        select(HelperStay)
        .join(
            HelperFlat,
            (HelperFlat.society_id == HelperStay.society_id)
            & (HelperFlat.helper_id == HelperStay.helper_id),
        )
        .where(
            HelperStay.society_id == uow.society_id,
            HelperFlat.id == link.id,
            HelperStay.entered_at >= first,
            HelperStay.entered_at < after,
            *_in_time(),
        )
        .order_by(HelperStay.entered_at)
    ).all()
    days = defaultdict(list)
    for row in rows:
        days[india_date(row.entered_at)].append(row)
    return HelperMonth(
        _mine(uow, link, get_row(uow, Helper, link.helper_id)),
        [HelperDay(day, stays) for day, stays in days.items()],
    )
