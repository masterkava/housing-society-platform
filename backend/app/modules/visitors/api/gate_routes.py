"""For guards. Kept apart from the rest, so that nothing else can slip into these answers
(RBAC_SECURITY.md section 6)."""

import uuid
from typing import Annotated, Literal

from fastapi import Depends, Query

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.http import (
    ClockDep,
    IdempotentCommand,
    in_society,
    problem_responses,
    society_router,
)
from app.modules.visitors.api.schemas import (
    CodeInput,
    GateBoard,
    GateFlatList,
    GateFlatView,
    GateHelperBoard,
    GateHelperView,
    GateIncidentList,
    GateIncidentView,
    GateName,
    GatePassView,
    GateVisitView,
    HelperExit,
    HelperGate,
    IncidentInput,
    PassEntryInput,
    VisitInput,
    VisitMove,
)
from app.modules.visitors.application import at_gate, helpers, in_office
from app.modules.visitors.application.common import (
    RECORD,
    REPORT_INCIDENT,
    Expected,
    Rule,
    Visit,
    read_rule,
)
from app.modules.visitors.domain.visits import (
    ANSWERABLE,
    EntryBasis,
    VisitKind,
    VisitStatus,
    override_by,
)

router = society_router("gate")
CONFLICT = problem_responses(409)
Records = Annotated[SocietyUnitOfWork, in_society(RECORD)]
Reports = Annotated[SocietyUnitOfWork, in_society(REPORT_INCIDENT)]
Command = Annotated[IdempotentCommand, Depends()]


def _without_answer(visit: Visit, rule: Rule) -> Literal["called", "supervisor"] | None:
    if visit.row.status not in ANSWERABLE:
        return None
    basis = override_by(rule.no_answer, was_asked=visit.row.answer_by is not None)
    if basis is None:
        return None
    return "called" if basis is EntryBasis.CALLED else "supervisor"


def _visit(visit: Visit, rule: Rule) -> GateVisitView:
    row, place = visit.row, visit.place
    return GateVisitView(
        id=row.id,
        kind=VisitKind(row.kind),
        status=VisitStatus(row.status),
        visitor_name=row.visitor_name,
        company=row.company,
        people_count=row.people_count,
        vehicle_number=row.vehicle_number,
        unit_label=place.unit_label if place else None,
        building=place.building if place else None,
        host=place.host if place else None,
        arrived_at=row.created_at,
        answer_by=row.answer_by,
        basis=EntryBasis(row.basis) if row.basis else None,
        without_answer=_without_answer(visit, rule),
        entered_at=row.entered_at,
        ended_at=row.ended_at,
    )


def _pass(found: Expected) -> GatePassView:
    row, place = found.row, found.place
    return GatePassView(
        id=row.id,
        kind=row.kind,
        visitor_name=row.visitor_name,
        people_left=row.people_count - row.admitted,
        vehicle_number=row.vehicle_number,
        unit_label=place.unit_label,
        building=place.building,
        host=place.host,
        valid_from=row.valid_from,
        valid_until=row.valid_until,
    )


@router.get("/gate", operation_id="getGateBoard", summary="Who is at the gate, inside and expected")
def get_board(uow: Records, clock: ClockDep) -> GateBoard:
    board = at_gate.read_board(uow, clock)
    return GateBoard(
        now=clock.now(),
        gates=[GateName.model_validate(gate) for gate in board.gates],
        visits=[_visit(visit, board.rule) for visit in board.visits],
        expected=[_pass(found) for found in board.expected],
    )


@router.get("/gate/flats", operation_id="findGateFlats", summary="Find a flat by its number")
def get_flats(
    uow: Records, clock: ClockDep, q: Annotated[str, Query(min_length=1, max_length=20)]
) -> GateFlatList:
    return GateFlatList(
        items=[GateFlatView.model_validate(flat) for flat in at_gate.find_flats(uow, clock, q)]
    )


@router.post(
    "/gate/visits",
    status_code=201,
    operation_id="recordVisit",
    summary="Somebody arrives. Asks the flat, where that is needed",
    responses=CONFLICT,
)
def post_visit(uow: Records, clock: ClockDep, command: Command, body: VisitInput) -> GateVisitView:
    return command.run(uow, RECORD, body, GateVisitView, lambda: _recorded(uow, clock, body))


def _recorded(uow: SocietyUnitOfWork, clock: Clock, body: VisitInput) -> GateVisitView:
    new = at_gate.NewVisit(**dict(body))
    return _visit(at_gate.record_visit(uow, clock, new), read_rule(uow))


@router.post(
    "/gate/visits/{visit_id}/move",
    operation_id="moveVisit",
    summary="They come in, leave or go away, or their parcel is kept or collected",
    responses=CONFLICT,
)
def post_move(uow: Records, clock: ClockDep, visit_id: uuid.UUID, body: VisitMove) -> GateVisitView:
    moved = at_gate.move_visit(uow, clock, visit_id, VisitStatus(body.to), body.reason)
    return _visit(moved, read_rule(uow))


@router.post(
    "/gate/code-checks",
    operation_id="checkPassCode",
    summary="Whom a code belongs to. Unknown, used and expired ones are not found",
)
def post_code(uow: Records, clock: ClockDep, body: CodeInput) -> GatePassView:
    return _pass(at_gate.check_code(uow, clock, body.code))


@router.post(
    "/gate/passes/{pass_id}/enter",
    status_code=201,
    operation_id="enterOnPass",
    summary="An expected visitor comes in",
    responses=CONFLICT,
)
def post_enter(
    uow: Records, clock: ClockDep, command: Command, pass_id: uuid.UUID, body: PassEntryInput
) -> GateVisitView:
    return command.run(
        uow,
        RECORD,
        body,
        GateVisitView,
        lambda: _visit(
            at_gate.admit_on_pass(
                uow, clock, pass_id, body.people_count, body.vehicle_number, body.gate_id
            ),
            read_rule(uow),
        ),
    )


# Daily help


def _helper(found: helpers.HelperAtGate) -> GateHelperView:
    row, stay = found.row, found.stay
    return GateHelperView(
        id=row.id,
        number=row.number,
        name=row.name,
        kind=row.kind,
        flats=[
            f"{place.unit_label}, {place.building}" if place.building else place.unit_label
            for place in found.flats
        ],
        entered_at=stay.entered_at if stay else None,
        left_at=stay.left_at if stay else None,
    )


@router.get(
    "/gate/helpers",
    operation_id="listGateHelpers",
    summary="Daily help: who is inside, and who may come in",
)
def get_helpers(
    uow: Records,
    clock: ClockDep,
    q: Annotated[str | None, Query(min_length=1, max_length=40)] = None,
) -> GateHelperBoard:
    board = helpers.read_helper_board(uow, clock, q)
    return GateHelperBoard(
        now=clock.now(),
        inside=[_helper(one) for one in board.inside],
        others=[_helper(one) for one in board.others],
        more=board.more,
    )


@router.post(
    "/gate/helpers/{helper_id}/enter",
    operation_id="helperComesIn",
    summary="They come in. Every flat that wants to know is told",
    responses=CONFLICT,
)
def post_helper_enter(
    uow: Records, clock: ClockDep, command: Command, helper_id: uuid.UUID, body: HelperGate
) -> GateHelperView:
    return command.run(
        uow,
        RECORD,
        body,
        GateHelperView,
        lambda: _helper(helpers.let_helper_in(uow, clock, helper_id, body.gate_id)),
    )


@router.post(
    "/gate/helpers/{helper_id}/leave",
    operation_id="helperLeaves",
    summary="They leave, or have left without anybody writing it down",
    responses=CONFLICT,
)
def post_helper_leave(
    uow: Records, clock: ClockDep, helper_id: uuid.UUID, body: HelperExit
) -> GateHelperView:
    return _helper(helpers.let_helper_out(uow, clock, helper_id, seen=body.seen))


def _incident(found: in_office.IncidentDetail) -> GateIncidentView:
    row = found.row
    return GateIncidentView(
        id=row.id,
        kind=row.kind,
        description=row.description,
        gate=found.gate,
        reported_by=found.reported_by,
        reported_at=row.created_at,
    )


@router.get(
    "/gate/incidents",
    operation_id="listShiftIncidents",
    summary="What was reported in this shift",
)
def get_incidents(uow: Reports, clock: ClockDep) -> GateIncidentList:
    return GateIncidentList(items=[_incident(one) for one in in_office.list_reported(uow, clock)])


@router.post(
    "/gate/incidents",
    status_code=201,
    operation_id="reportIncident",
    summary="Report that something happened",
    responses=CONFLICT,
)
def post_incident(
    uow: Reports, clock: ClockDep, command: Command, body: IncidentInput
) -> GateIncidentView:
    return command.run(
        uow,
        REPORT_INCIDENT,
        body,
        GateIncidentView,
        lambda: _incident(
            in_office.report_incident(uow, clock, body.kind, body.description, body.gate_id)
        ),
    )
