"""Visitors for the people who live somewhere, and for the office."""

import uuid
from typing import Annotated, Any

from app.core.database import SocietyUnitOfWork
from app.core.fields import Cursor, Day, Limit
from app.core.http import ClockDep, in_society, problem_responses, society_router
from app.modules.visitors.api.schemas import (
    AnswerInput,
    DeliveryChoiceInput,
    GateChange,
    GateSettingsView,
    GateView,
    IncidentList,
    IncidentView,
    LogEntryView,
    MyVisitorsView,
    NewGate,
    OutcomeInput,
    PassInput,
    RuleInput,
    VisitList,
    VisitLog,
    VisitorHomeView,
    VisitorPassView,
    VisitView,
)
from app.modules.visitors.application import at_home, in_office
from app.modules.visitors.application.common import (
    AT_HOME,
    CLOSE_INCIDENT,
    MANAGE_GATE,
    READ_INCIDENTS,
    READ_LOG,
    READ_OWN,
    Expected,
    Visit,
)
from app.modules.visitors.application.in_office import Show
from app.modules.visitors.domain.visits import VisitKind
from app.modules.visitors.infrastructure.tables import Gate
from app.shared.pagination import DEFAULT_PAGE_SIZE

router = society_router("visitors")
CONFLICT = problem_responses(409)
AtHome = Annotated[SocietyUnitOfWork, in_society(AT_HOME)]
ReadsOwn = Annotated[SocietyUnitOfWork, in_society(READ_OWN)]
Manages = Annotated[SocietyUnitOfWork, in_society(MANAGE_GATE)]


def _fields(visit: Visit) -> dict[str, Any]:
    row = visit.row
    return {
        "id": row.id,
        "kind": row.kind,
        "status": row.status,
        "visitor_name": row.visitor_name,
        "company": row.company,
        "people_count": row.people_count,
        "vehicle_number": row.vehicle_number,
        "unit_label": visit.place.unit_label if visit.place else None,
        "gate": visit.gate,
        "arrived_at": row.created_at,
        "answer_by": row.answer_by,
        "basis": row.basis,
        "reason": row.reason,
        "answered_by": visit.answered_by,
        "entered_at": row.entered_at,
        "ended_at": row.ended_at,
    }


def _pass(found: Expected) -> VisitorPassView:
    row = found.row
    return VisitorPassView(
        id=row.id,
        kind=row.kind,
        visitor_name=row.visitor_name,
        people_count=row.people_count,
        admitted=row.admitted,
        vehicle_number=row.vehicle_number,
        unit_label=found.place.unit_label,
        valid_from=row.valid_from,
        valid_until=row.valid_until,
        code=row.code,
    )


# At home


@router.get(
    "/my-visitors",
    operation_id="getMyVisitors",
    summary="Who is here now, who is expected, and what happens with deliveries",
)
def get_my_visitors(uow: ReadsOwn, clock: ClockDep) -> MyVisitorsView:
    mine = at_home.read_my_visitors(uow, clock)
    return MyVisitorsView(
        homes=[VisitorHomeView.model_validate(home) for home in mine.homes],
        open=[VisitView(**_fields(visit)) for visit in mine.open],
        passes=[_pass(found) for found in mine.passes],
    )


@router.get("/my-visits", operation_id="listMyVisits", summary="Who has been, the latest first")
def get_my_visits(
    uow: ReadsOwn, clock: ClockDep, limit: Limit = DEFAULT_PAGE_SIZE, cursor: Cursor = None
) -> VisitList:
    page = at_home.list_my_visits(uow, clock, limit=limit, cursor=cursor)
    return VisitList(
        items=[VisitView(**_fields(visit)) for visit in page.items], next_cursor=page.next_cursor
    )


@router.post(
    "/visits/{visit_id}/answer",
    operation_id="answerVisit",
    summary="Tell the guard what to do",
    responses=CONFLICT,
)
def post_answer(uow: AtHome, clock: ClockDep, visit_id: uuid.UUID, body: AnswerInput) -> VisitView:
    return VisitView(**_fields(at_home.answer_visit(uow, clock, visit_id, body.answer)))


@router.post(
    "/occupancies/{occupancy_id}/visitor-passes",
    status_code=201,
    operation_id="createVisitorPass",
    summary="Expect somebody. The visitor tells the code to the guard",
    responses=CONFLICT,
)
def post_pass(
    uow: AtHome, clock: ClockDep, occupancy_id: uuid.UUID, body: PassInput
) -> VisitorPassView:
    new = at_home.NewPass(**{**dict(body), "kind": VisitKind(body.kind)})
    return _pass(at_home.issue_pass(uow, clock, occupancy_id, new))


@router.post(
    "/visitor-passes/{pass_id}/cancel",
    status_code=204,
    operation_id="cancelVisitorPass",
    summary="No longer expect them",
    responses=CONFLICT,
)
def post_cancel(uow: AtHome, clock: ClockDep, pass_id: uuid.UUID) -> None:
    at_home.cancel_pass(uow, clock, pass_id)


@router.put(
    "/occupancies/{occupancy_id}/delivery-choice",
    status_code=204,
    operation_id="saveDeliveryChoice",
    summary="What the guard does with every delivery for this home",
)
def put_deliveries(
    uow: AtHome, clock: ClockDep, occupancy_id: uuid.UUID, body: DeliveryChoiceInput
) -> None:
    at_home.choose_deliveries(uow, clock, occupancy_id, body.choice)


# The office


@router.get(
    "/visits",
    operation_id="listVisits",
    summary="Who came in the last 90 days, the latest first. Each look is recorded",
)
def get_visits(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_LOG)],
    clock: ClockDep,
    show: Show = Show.ALL,
    unit_id: uuid.UUID | None = None,
    day: Day | None = None,
    limit: Limit = DEFAULT_PAGE_SIZE,
    cursor: Cursor = None,
) -> VisitLog:
    chosen = in_office.LogFilter(show, unit_id, day)
    page = in_office.list_visits(uow, clock, chosen, limit=limit, cursor=cursor)
    return VisitLog(
        items=[
            LogEntryView(**_fields(visit), recorded_by=visit.recorded_by) for visit in page.items
        ],
        next_cursor=page.next_cursor,
    )


def _gate(row: Gate) -> GateView:
    return GateView(id=row.id, version=row.version, name=row.name, in_use=row.closed_at is None)


@router.get("/gate-settings", operation_id="getGateSettings", summary="The gates and their rule")
def get_settings(uow: Manages) -> GateSettingsView:
    found = in_office.read_settings(uow)
    return GateSettingsView(
        version=found.rule.version,
        no_answer=found.rule.no_answer,
        answer_minutes=found.rule.answer_minutes,
        gates=[_gate(gate) for gate in found.gates],
    )


@router.put(
    "/gate-settings",
    status_code=204,
    operation_id="saveGateRule",
    summary="What a guard does when a flat does not answer",
    responses=CONFLICT,
)
def put_rule(uow: Manages, clock: ClockDep, body: RuleInput) -> None:
    in_office.save_rule(uow, clock, body.version, body.no_answer, body.answer_minutes)


@router.post(
    "/gates",
    status_code=201,
    operation_id="createGate",
    summary="Add a gate",
)
def post_gate(uow: Manages, clock: ClockDep, body: NewGate) -> GateView:
    return _gate(in_office.add_gate(uow, clock, body.name))


@router.put(
    "/gates/{gate_id}",
    operation_id="updateGate",
    summary="Rename a gate, or take it out of use",
    responses=CONFLICT,
)
def put_gate(uow: Manages, clock: ClockDep, gate_id: uuid.UUID, body: GateChange) -> GateView:
    return _gate(
        in_office.change_gate(uow, clock, gate_id, body.version, body.name, in_use=body.in_use)
    )


def _incident(found: in_office.IncidentDetail) -> IncidentView:
    row = found.row
    return IncidentView(
        id=row.id,
        kind=row.kind,
        description=row.description,
        gate=found.gate,
        reported_by=found.reported_by,
        reported_at=row.created_at,
        outcome=row.outcome,
        closed_at=row.closed_at,
    )


@router.get("/incidents", operation_id="listIncidents", summary="What guards reported")
def get_incidents(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_INCIDENTS)],
    limit: Limit = DEFAULT_PAGE_SIZE,
    cursor: Cursor = None,
) -> IncidentList:
    page = in_office.list_incidents(uow, limit=limit, cursor=cursor)
    return IncidentList(items=[_incident(one) for one in page.items], next_cursor=page.next_cursor)


@router.post(
    "/incidents/{incident_id}/close",
    operation_id="closeIncident",
    summary="Say what was done about it",
    responses=CONFLICT,
)
def post_close(
    uow: Annotated[SocietyUnitOfWork, in_society(CLOSE_INCIDENT)],
    clock: ClockDep,
    incident_id: uuid.UUID,
    body: OutcomeInput,
) -> IncidentView:
    return _incident(in_office.close_incident(uow, clock, incident_id, body.outcome))
