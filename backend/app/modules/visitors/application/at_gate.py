"""What a guard does. Everything returned from here is meant for a guard's eyes: no phone numbers,
no owners, and no visitors of earlier shifts."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import or_, select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid, NotFound
from app.core.events import EventPayload, Queue, Received, SocietyEvent, publish
from app.core.records import created, get_row, touch
from app.modules.notifications.public import NewMessage, tell_members, withdraw_messages
from app.modules.people.public import accounts_of_parties
from app.modules.property.public import HouseholdNow, households_now
from app.modules.society.public import UnitFilter, current_unit, find_units, present_nodes
from app.modules.visitors.application.common import (
    RECORD,
    SHIFT,
    Expected,
    NotNow,
    Rule,
    Visit,
    audit,
    describe,
    host_names,
    open_gates,
    places_of,
    plate,
    read_rule,
    require_gate,
)
from app.modules.visitors.domain.visits import (
    OVER,
    DeliveryChoice,
    EntryBasis,
    PassStatus,
    VisitKind,
    VisitStatus,
    may_follow,
    override_by,
    who,
)
from app.modules.visitors.infrastructure.tables import (
    DeliveryPreference,
    Gate,
    GateEntry,
    Pass,
)

SOURCE = "visitors.visit"
# Passes that begin later than this do not concern the guard yet.
SOON = timedelta(hours=12)
# More than this at one gate at one time is not a list that somebody reads.
MOST = 300


class AnswerDue(EventPayload):
    visit_id: uuid.UUID


ANSWER_DUE = SocietyEvent("visitors.answer_due.v1", AnswerDue, Queue.CRITICAL)


class NotAllowedIn(Conflict):
    code = "visitors.not_allowed_in"
    title = "The society does not want anybody let in without an answer"


class PassNotValid(Conflict):
    code = "visitors.pass_not_valid"
    title = "This pass cannot be used now"


@dataclass(frozen=True)
class Board:
    gates: Sequence[Gate]
    rule: Rule
    visits: Sequence[Visit]
    expected: Sequence[Expected]


@dataclass(frozen=True)
class GateHousehold:
    occupancy_id: uuid.UUID
    host: str


@dataclass(frozen=True)
class GateFlat:
    unit_id: uuid.UUID
    label: str
    building: str | None
    households: Sequence[GateHousehold]


@dataclass(frozen=True)
class NewVisit:
    kind: VisitKind
    unit_id: uuid.UUID | None = None
    # Only where several households share the flat.
    occupancy_id: uuid.UUID | None = None
    visitor_name: str | None = None
    company: str | None = None
    people_count: int = 1
    vehicle_number: str | None = None
    gate_id: uuid.UUID | None = None


# Looking


def read_board(uow: SocietyUnitOfWork, clock: Clock) -> Board:
    """Everything on the guard's screen in one answer, because it is asked for every few seconds."""
    uow.authorise(RECORD)
    now = clock.now()
    rows = uow.session.scalars(
        select(GateEntry)
        .where(
            GateEntry.society_id == uow.society_id,
            or_(GateEntry.ended_at.is_(None), GateEntry.ended_at > now - SHIFT),
        )
        # Whoever is still here comes before those who have left.
        .order_by(GateEntry.ended_at.is_not(None), GateEntry.id.desc())
        .limit(MOST)
    ).all()
    passes = uow.session.scalars(
        select(Pass)
        .where(
            Pass.society_id == uow.society_id,
            Pass.status == PassStatus.ISSUED,
            Pass.valid_until > now,
            Pass.valid_from < now + SOON,
        )
        .order_by(Pass.valid_from, Pass.id)
        .limit(MOST)
    ).all()
    return Board(
        open_gates(uow), read_rule(uow), describe(uow, clock, rows), _living(uow, clock, passes)
    )


def _living(uow: SocietyUnitOfWork, clock: Clock, rows: Sequence[Pass]) -> list[Expected]:
    """Without those of households that have moved out."""
    present = {
        home.occupancy_id
        for home in households_now(uow, clock, occupancy_ids={row.occupancy_id for row in rows})
    }
    rows = [row for row in rows if row.occupancy_id in present]
    places = places_of(uow, clock, rows)
    return [Expected(row, places[row.id]) for row in rows]


def find_flats(uow: SocietyUnitOfWork, clock: Clock, search: str) -> list[GateFlat]:
    """By number, never by the name of somebody."""
    uow.authorise(RECORD)
    units = find_units(uow, UnitFilter(search=search), limit=12).items
    homes = households_now(uow, clock, unit_ids=[unit.id for unit in units])
    hosts = host_names(uow, homes)
    buildings = {node.id: node.name for node in present_nodes(uow)}
    return [
        GateFlat(
            unit.id,
            unit.label,
            buildings.get(unit.node_id) if unit.node_id else None,
            [
                GateHousehold(home.occupancy_id, hosts.get(home.occupancy_id, ""))
                for home in homes
                if home.unit_id == unit.id
            ],
        )
        for unit in units
    ]


def check_code(uow: SocietyUnitOfWork, clock: Clock, code: str) -> Expected:
    uow.authorise(RECORD)
    now = clock.now()
    # A code is used again on another day, so the newest one counts.
    row = uow.session.scalar(
        select(Pass)
        .where(Pass.society_id == uow.society_id, Pass.code == code, Pass.valid_until > now)
        .order_by(Pass.id.desc())
        .limit(1)
    )
    found = _living(uow, clock, [row]) if row and row.status == PassStatus.ISSUED else []
    if not found:
        raise NotFound
    return found[0]


# Somebody arrives


def record_visit(uow: SocietyUnitOfWork, clock: Clock, new: NewVisit) -> Visit:
    """Asks the household, unless the visitor needs nobody's answer."""
    uow.authorise(RECORD)
    require_gate(uow, new.gate_id)
    if new.kind is VisitKind.EMERGENCY:
        needs_name = False
    else:
        needs_name = new.unit_id is None or new.kind in (VisitKind.GUEST, VisitKind.SERVICE)
    if needs_name and not new.visitor_name:
        raise Invalid(fields=[FieldError("body.visitor_name", "missing", "Who is it?")])
    home = _home(uow, clock, new)
    row = GateEntry(
        **created(uow, clock),
        gate_id=new.gate_id,
        unit_id=new.unit_id,
        occupancy_id=home.occupancy_id if home else None,
        kind=new.kind,
        status=VisitStatus.UNANSWERED,
        visitor_name=new.visitor_name,
        company=new.company,
        people_count=new.people_count,
        vehicle_number=plate(new.vehicle_number),
    )
    now = clock.now()
    if new.kind is VisitKind.EMERGENCY:
        row.status, row.basis, row.entered_at = VisitStatus.INSIDE, EntryBasis.EMERGENCY, now
    elif new.unit_id is None:
        row.status, row.basis, row.entered_at = VisitStatus.INSIDE, EntryBasis.SOCIETY, now
    else:
        _apply_choice(uow, row)
    asked = accounts_of_parties(uow, home.people) if home and row.basis is None else set()
    if asked:
        row.status = VisitStatus.WAITING
        row.answer_by = now + timedelta(minutes=read_rule(uow).answer_minutes)
    uow.session.add(row)
    uow.session.flush()
    visit = describe(uow, clock, [row])[0]
    if row.answer_by:
        _tell(uow, clock, visit, "visitors.at_gate", asked)
        publish(uow, ANSWER_DUE, AnswerDue(visit_id=row.id), clock, not_before=row.answer_by)
    if row.basis == EntryBasis.EMERGENCY:
        audit(uow, clock, "visit.emergency", row.id)
        _tell_household(uow, clock, visit, "visitors.came_in")
    return visit


def _home(uow: SocietyUnitOfWork, clock: Clock, new: NewVisit) -> HouseholdNow | None:
    if new.unit_id is None:
        if new.occupancy_id is not None:
            raise Invalid(fields=[FieldError("body.unit_id", "missing", "Which flat?")])
        return None
    current_unit(uow, new.unit_id)
    homes = households_now(uow, clock, unit_ids=[new.unit_id])
    if new.occupancy_id is None and len(homes) > 1 and new.kind is not VisitKind.EMERGENCY:
        # One household must not learn about the visitors of the other.
        raise Invalid(
            fields=[FieldError("body.occupancy_id", "choose_household", "Which household?")]
        )
    if new.occupancy_id is None:
        return homes[0] if len(homes) == 1 else None
    found = next((home for home in homes if home.occupancy_id == new.occupancy_id), None)
    if found is None:
        raise NotFound
    return found


def _apply_choice(uow: SocietyUnitOfWork, row: GateEntry) -> None:
    if row.kind != VisitKind.DELIVERY or row.occupancy_id is None:
        return
    choice = uow.session.scalar(
        select(DeliveryPreference.choice).where(
            DeliveryPreference.society_id == uow.society_id,
            DeliveryPreference.occupancy_id == row.occupancy_id,
        )
    )
    if choice == DeliveryChoice.LET_IN:
        row.status, row.basis = VisitStatus.APPROVED, EntryBasis.CHOICE
    elif choice == DeliveryChoice.LEAVE_AT_GATE:
        row.status, row.basis = VisitStatus.KEEP_PARCEL, EntryBasis.CHOICE


def admit_on_pass(
    uow: SocietyUnitOfWork,
    clock: Clock,
    pass_id: uuid.UUID,
    people_count: int,
    vehicle_number: str | None,
    gate_id: uuid.UUID | None,
) -> Visit:
    """A party may come one after another, up to the number that the household said."""
    uow.authorise(RECORD)
    require_gate(uow, gate_id)
    used, now = get_row(uow, Pass, pass_id, lock=True), clock.now()
    if (
        used.status != PassStatus.ISSUED
        or not used.valid_from <= now < used.valid_until
        or not households_now(uow, clock, occupancy_ids=[used.occupancy_id])
    ):
        raise PassNotValid
    if people_count > used.people_count - used.admitted:
        raise Invalid(
            fields=[FieldError("body.people_count", "more_than_expected", "Ask the flat")]
        )
    touch(uow, clock, used, used.version)
    used.admitted += people_count
    if used.admitted == used.people_count:
        used.status = PassStatus.USED
    row = GateEntry(
        **created(uow, clock),
        gate_id=gate_id,
        unit_id=used.unit_id,
        occupancy_id=used.occupancy_id,
        pass_id=used.id,
        kind=used.kind,
        status=VisitStatus.INSIDE,
        basis=EntryBasis.PASS,
        visitor_name=used.visitor_name,
        people_count=people_count,
        vehicle_number=plate(vehicle_number) or used.vehicle_number,
        entered_at=now,
    )
    uow.session.add(row)
    uow.session.flush()
    visit = describe(uow, clock, [row])[0]
    _tell_household(uow, clock, visit, "visitors.came_in")
    return visit


# What becomes of them


def move_visit(
    uow: SocietyUnitOfWork,
    clock: Clock,
    visit_id: uuid.UUID,
    to: VisitStatus,
    reason: str | None = None,
) -> Visit:
    """The same step twice is no mistake: a guard taps again when the network is slow."""
    uow.authorise(RECORD)
    row = get_row(uow, GateEntry, visit_id, lock=True)
    now, before = clock.now(), VisitStatus(row.status)
    if before in OVER and row.ended_at is not None and row.ended_at <= now - SHIFT:
        raise NotFound
    if before is to:
        return describe(uow, clock, [row])[0]
    if not may_follow(before, to):
        raise NotNow
    if to is VisitStatus.AT_GATE and row.kind != VisitKind.DELIVERY:
        raise NotNow
    if to is VisitStatus.INSIDE and before is not VisitStatus.APPROVED:
        _let_in_without_answer(uow, clock, row, reason)
    elif to is VisitStatus.AT_GATE and row.basis is None:
        row.basis = EntryBasis.GUARD
    touch(uow, clock, row, row.version)
    row.status = to
    if to is VisitStatus.INSIDE:
        row.entered_at = now
    if to in OVER:
        row.ended_at = now
    uow.session.flush()
    if before is not VisitStatus.INSIDE:
        # The question is settled, or the parcel is gone.
        withdraw_messages(uow, clock, SOURCE, row.id)
    visit = describe(uow, clock, [row])[0]
    if to is VisitStatus.AT_GATE:
        _tell_household(uow, clock, visit, "visitors.parcel")
    elif to is VisitStatus.INSIDE and row.basis != EntryBasis.RESIDENT:
        _tell_household(uow, clock, visit, "visitors.came_in")
    return visit


def _let_in_without_answer(
    uow: SocietyUnitOfWork, clock: Clock, row: GateEntry, reason: str | None
) -> None:
    basis = override_by(read_rule(uow).no_answer, was_asked=row.answer_by is not None)
    if basis is None:
        raise NotAllowedIn
    if reason is None:
        raise Invalid(fields=[FieldError("body.reason", "missing", "Who said yes?")])
    row.basis, row.reason = basis, reason
    audit(uow, clock, "visit.let_in_without_answer", row.id, reason)


class AnswerClock:
    """Marks a question that nobody answered in time. A late answer still counts."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock

    def handle(self, uow: SocietyUnitOfWork, event: Received[AnswerDue]) -> None:
        row = get_row(uow, GateEntry, event.payload.visit_id, lock=True)
        if row.status == VisitStatus.WAITING:
            touch(uow, self._clock, row, row.version)
            row.status = VisitStatus.UNANSWERED


# Telling the household


def _tell(
    uow: SocietyUnitOfWork, clock: Clock, visit: Visit, template: str, accounts: set[uuid.UUID]
) -> None:
    row = visit.row
    values = {
        "who": who(row.kind, row.visitor_name, row.company),
        "flat": visit.place.unit_label if visit.place else "",
    }
    # Somebody at the door at eleven in the evening is news now, and not in the morning.
    urgent = template == "visitors.came_in"
    tell_members(uow, clock, NewMessage(template, values, SOURCE, row.id, urgent=urgent), accounts)


def _tell_household(uow: SocietyUnitOfWork, clock: Clock, visit: Visit, template: str) -> None:
    if visit.row.occupancy_id is None:
        return
    for home in households_now(uow, clock, occupancy_ids=[visit.row.occupancy_id]):
        _tell(uow, clock, visit, template, accounts_of_parties(uow, home.people))
