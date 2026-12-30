"""What a household does about its visitors. Whoever lived in the flat before is not shown."""

import secrets
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select

from app.core.access import Scope
from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid, NotFound
from app.core.paging import id_from_cursor
from app.core.records import created, touch
from app.modules.notifications.public import withdraw_messages
from app.modules.property.public import households_now, my_occupancies
from app.modules.society.public import known_units
from app.modules.visitors.application.at_gate import SOURCE
from app.modules.visitors.application.common import (
    AT_HOME,
    READ_OWN,
    Expected,
    NotNow,
    Visit,
    describe,
    places_of,
    plate,
)
from app.modules.visitors.domain.visits import (
    ANSWERABLE,
    DeliveryChoice,
    EntryBasis,
    GateAnswer,
    PassStatus,
    VisitKind,
    VisitStatus,
)
from app.modules.visitors.infrastructure.tables import DeliveryPreference, GateEntry, Pass
from app.shared.pagination import Page, encode_cursor

LONGEST = timedelta(hours=24)
FARTHEST = timedelta(days=30)
MOST_PASSES = 20


class TooManyPasses(Conflict):
    code = "visitors.too_many_passes"
    title = "Your home expects many visitors already. Cancel one first"


@dataclass(frozen=True)
class NewPass:
    kind: VisitKind
    visitor_name: str
    valid_from: datetime
    valid_until: datetime
    people_count: int = 1
    vehicle_number: str | None = None


@dataclass(frozen=True)
class VisitorHome:
    occupancy_id: uuid.UUID
    unit_label: str
    deliveries: DeliveryChoice


@dataclass(frozen=True)
class MyVisitors:
    homes: Sequence[VisitorHome]
    # Those who are at the gate or inside now.
    open: Sequence[Visit]
    passes: Sequence[Expected]


def read_my_visitors(uow: SocietyUnitOfWork, clock: Clock) -> MyVisitors:
    uow.authorise(READ_OWN)
    mine = my_occupancies(uow, clock, AT_HOME)
    if not mine:
        return MyVisitors([], [], [])
    homes = households_now(uow, clock, occupancy_ids=mine)
    units = known_units(uow, {home.unit_id for home in homes})
    choices = {
        row.occupancy_id: DeliveryChoice(row.choice)
        for row in uow.session.scalars(
            select(DeliveryPreference).where(
                DeliveryPreference.society_id == uow.society_id,
                DeliveryPreference.occupancy_id.in_(mine),
            )
        )
    }
    here = uow.session.scalars(
        select(GateEntry)
        .where(
            GateEntry.society_id == uow.society_id,
            GateEntry.occupancy_id.in_(mine),
            GateEntry.ended_at.is_(None),
        )
        .order_by(GateEntry.id.desc())
        .limit(100)
    ).all()
    passes = uow.session.scalars(
        select(Pass)
        .where(
            Pass.society_id == uow.society_id,
            Pass.occupancy_id.in_(mine),
            Pass.status == PassStatus.ISSUED,
            Pass.valid_until > clock.now(),
        )
        .order_by(Pass.valid_from, Pass.id)
    ).all()
    places = places_of(uow, clock, passes)
    return MyVisitors(
        [
            VisitorHome(
                home.occupancy_id,
                units[home.unit_id].label,
                choices.get(home.occupancy_id, DeliveryChoice.ASK),
            )
            for home in homes
        ],
        describe(uow, clock, here),
        [Expected(row, places[row.id]) for row in passes],
    )


def list_my_visits(
    uow: SocietyUnitOfWork, clock: Clock, *, limit: int, cursor: str | None = None
) -> Page[Visit]:
    """Those who have been, the latest first."""
    uow.authorise(READ_OWN)
    query = select(GateEntry).where(
        GateEntry.society_id == uow.society_id,
        GateEntry.occupancy_id.in_(my_occupancies(uow, clock, AT_HOME)),
        GateEntry.ended_at.is_not(None),
    )
    if cursor is not None:
        query = query.where(GateEntry.id < id_from_cursor(cursor))
    rows = uow.session.scalars(query.order_by(GateEntry.id.desc()).limit(limit + 1)).all()
    page = rows[:limit]
    return Page(
        describe(uow, clock, page), encode_cursor(page[-1].id) if len(rows) > limit else None
    )


def answer_visit(
    uow: SocietyUnitOfWork, clock: Clock, visit_id: uuid.UUID, answer: GateAnswer
) -> Visit:
    """The first answer of the household counts."""
    row = uow.session.scalar(
        select(GateEntry)
        .where(GateEntry.society_id == uow.society_id, GateEntry.id == visit_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    # An unknown visitor is refused like somebody else's.
    uow.authorise(AT_HOME, Scope("occupancy", (row and row.occupancy_id) or visit_id))
    if row is None or row.occupancy_id is None:
        raise NotFound
    if row.status not in ANSWERABLE:
        raise NotNow
    if answer is GateAnswer.LEAVE_AT_GATE and row.kind != VisitKind.DELIVERY:
        raise Invalid(fields=[FieldError("body.answer", "only_deliveries", "Only for deliveries")])
    touch(uow, clock, row, row.version)
    row.status = {
        GateAnswer.LET_IN: VisitStatus.APPROVED,
        GateAnswer.LEAVE_AT_GATE: VisitStatus.KEEP_PARCEL,
        GateAnswer.REFUSE: VisitStatus.REFUSED,
    }[answer]
    row.basis = EntryBasis.RESIDENT
    row.answered_by, row.answered_at = uow.context.actor.user_id, clock.now()
    uow.session.flush()
    withdraw_messages(uow, clock, SOURCE, row.id)
    return describe(uow, clock, [row])[0]


# Expecting somebody


def issue_pass(
    uow: SocietyUnitOfWork, clock: Clock, occupancy_id: uuid.UUID, new: NewPass
) -> Expected:
    uow.authorise(AT_HOME, Scope("occupancy", occupancy_id))
    homes = households_now(uow, clock, occupancy_ids=[occupancy_id])
    if not homes:
        raise NotFound
    now = clock.now()
    if new.valid_until <= max(new.valid_from, now):
        raise Invalid(
            fields=[FieldError("body.valid_until", "before_start", "Choose a later time")]
        )
    if new.valid_until - new.valid_from > LONGEST:
        raise Invalid(fields=[FieldError("body.valid_until", "one_day", "At most one day")])
    if new.valid_from > now + FARTHEST:
        raise Invalid(fields=[FieldError("body.valid_from", "too_far_ahead", "At most 30 days")])
    # Two passes with one code would let the wrong person in.
    uow.lock("visitors.pass")
    usable = (
        Pass.society_id == uow.society_id,
        Pass.status == PassStatus.ISSUED,
        Pass.valid_until > now,
    )
    count = uow.session.scalar(
        select(func.count()).select_from(Pass).where(*usable, Pass.occupancy_id == occupancy_id)
    )
    if (count or 0) >= MOST_PASSES:
        raise TooManyPasses
    taken = set(
        uow.session.scalars(
            select(Pass.code).where(Pass.society_id == uow.society_id, Pass.valid_until > now)
        )
    )
    code = _new_code()
    while code in taken:
        code = _new_code()
    row = Pass(
        **created(uow, clock),
        unit_id=homes[0].unit_id,
        occupancy_id=occupancy_id,
        kind=new.kind,
        visitor_name=new.visitor_name,
        vehicle_number=plate(new.vehicle_number),
        people_count=new.people_count,
        admitted=0,
        valid_from=new.valid_from,
        valid_until=new.valid_until,
        code=code,
        status=PassStatus.ISSUED,
    )
    uow.session.add(row)
    uow.session.flush()
    return Expected(row, places_of(uow, clock, [row])[row.id])


def _new_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def cancel_pass(uow: SocietyUnitOfWork, clock: Clock, pass_id: uuid.UUID) -> None:
    row = uow.session.scalar(
        select(Pass).where(Pass.society_id == uow.society_id, Pass.id == pass_id).with_for_update()
    )
    uow.authorise(AT_HOME, Scope("occupancy", row.occupancy_id if row else pass_id))
    if row is None:
        raise NotFound
    if row.status != PassStatus.ISSUED:
        raise NotNow
    touch(uow, clock, row, row.version)
    row.status = PassStatus.CANCELLED


def choose_deliveries(
    uow: SocietyUnitOfWork, clock: Clock, occupancy_id: uuid.UUID, choice: DeliveryChoice
) -> None:
    uow.authorise(AT_HOME, Scope("occupancy", occupancy_id))
    if not households_now(uow, clock, occupancy_ids=[occupancy_id]):
        raise NotFound
    uow.lock(f"visitors.deliveries:{occupancy_id}")
    row = uow.session.scalar(
        select(DeliveryPreference).where(
            DeliveryPreference.society_id == uow.society_id,
            DeliveryPreference.occupancy_id == occupancy_id,
        )
    )
    if row is None:
        uow.session.add(
            DeliveryPreference(**created(uow, clock), occupancy_id=occupancy_id, choice=choice)
        )
    elif row.choice != choice:
        touch(uow, clock, row, row.version)
        row.choice = choice
