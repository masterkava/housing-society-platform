"""The society itself, its buildings and its flats."""

import uuid
from collections.abc import Sequence
from typing import Annotated

from app.core.database import SocietyUnitOfWork
from app.core.fields import Cursor, Limit, Search
from app.core.http import ClockDep, in_society, problem_responses, society_router
from app.modules.society.api.schemas import (
    JurisdictionView,
    ListedNode,
    MeasurementInput,
    MeasurementView,
    NodeChange,
    NodeInput,
    NodeList,
    NodeView,
    ProfileDetails,
    ProfileInput,
    SocietyProfileView,
    UnitBatch,
    UnitChange,
    UnitDetail,
    UnitList,
    UnitPage,
    UnitView,
)
from app.modules.society.application.profile import (
    READ_PROFILE,
    UPDATE_PROFILE,
    ProfileInUse,
    read_profile,
    save_profile,
)
from app.modules.society.application.structure import (
    MANAGE_STRUCTURE,
    READ_STRUCTURE,
    NewNode,
    add_node,
    change_node,
    list_nodes,
    remove_node,
)
from app.modules.society.application.units import (
    NewMeasurement,
    NewUnit,
    UnitFilter,
    add_units,
    change_unit,
    list_units,
    measure_unit,
    read_unit,
)
from app.modules.society.domain.structure import MEASURED_IN, MeasurementKind
from app.modules.society.infrastructure.tables import Unit, UnitMeasurement
from app.shared.pagination import DEFAULT_PAGE_SIZE

router = society_router("society")
CONFLICT = problem_responses(409)


def _profile(profile: ProfileInUse) -> SocietyProfileView:
    return SocietyProfileView(
        name=profile.registration.name,
        organisation_type=profile.registration.organisation_type,
        state_code=profile.registration.state_code,
        details=profile.details and ProfileDetails.model_validate(profile.details),
        jurisdiction=JurisdictionView.model_validate(profile.jurisdiction),
    )


@router.get("/profile", operation_id="getSocietyProfile", summary="The society's own details")
def get_profile(uow: Annotated[SocietyUnitOfWork, in_society(READ_PROFILE)]) -> SocietyProfileView:
    return _profile(read_profile(uow))


@router.put(
    "/profile",
    operation_id="saveSocietyProfile",
    summary="Save the society's details",
    responses=CONFLICT,
)
def put_profile(
    uow: Annotated[SocietyUnitOfWork, in_society(UPDATE_PROFILE)],
    clock: ClockDep,
    body: ProfileInput,
) -> SocietyProfileView:
    return _profile(save_profile(uow, clock, body.model_dump(exclude={"version"}), body.version))


@router.get(
    "/structure-nodes",
    operation_id="listStructureNodes",
    summary="Phases, towers, buildings and wings",
)
def get_nodes(uow: Annotated[SocietyUnitOfWork, in_society(READ_STRUCTURE)]) -> NodeList:
    return NodeList(
        items=[
            ListedNode(**NodeView.model_validate(node).model_dump(), unit_count=units)
            for node, units in list_nodes(uow)
        ]
    )


@router.post(
    "/structure-nodes",
    status_code=201,
    operation_id="createStructureNode",
    summary="Add a phase, tower, building or wing",
    responses=CONFLICT,
)
def post_node(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE_STRUCTURE)],
    clock: ClockDep,
    body: NodeInput,
) -> NodeView:
    return NodeView.model_validate(add_node(uow, clock, NewNode(**body.model_dump())))


@router.put(
    "/structure-nodes/{node_id}",
    operation_id="updateStructureNode",
    summary="Rename or move it",
    responses=CONFLICT,
)
def put_node(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE_STRUCTURE)],
    clock: ClockDep,
    node_id: uuid.UUID,
    body: NodeChange,
) -> NodeView:
    node = change_node(
        uow,
        clock,
        node_id,
        body.version,
        name=body.name,
        parent_id=body.parent_id,
        has_lift=body.has_lift,
    )
    return NodeView.model_validate(node)


@router.post(
    "/structure-nodes/{node_id}/remove",
    status_code=204,
    operation_id="removeStructureNode",
    summary="Remove an empty one",
    responses=CONFLICT,
)
def post_remove_node(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE_STRUCTURE)],
    clock: ClockDep,
    node_id: uuid.UUID,
) -> None:
    remove_node(uow, clock, node_id)


@router.get("/units", operation_id="listUnits", summary="Flats, sorted by label")
def get_units(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_STRUCTURE)],
    node_id: uuid.UUID | None = None,
    q: Search = None,
    include_ended: bool = False,
    limit: Limit = DEFAULT_PAGE_SIZE,
    cursor: Cursor = None,
) -> UnitPage:
    page = list_units(uow, UnitFilter(node_id, q, include_ended), limit=limit, cursor=cursor)
    return UnitPage(
        items=[UnitView.model_validate(unit) for unit in page.items], next_cursor=page.next_cursor
    )


@router.post(
    "/units",
    status_code=201,
    operation_id="createUnits",
    summary="Add flats, all or none of them",
    responses=CONFLICT,
)
def post_units(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE_STRUCTURE)],
    clock: ClockDep,
    body: UnitBatch,
) -> UnitList:
    units = add_units(uow, clock, [NewUnit(**item.model_dump()) for item in body.items])
    return UnitList(items=[UnitView.model_validate(unit) for unit in units])


def _detail(found: tuple[Unit, Sequence[UnitMeasurement]]) -> UnitDetail:
    unit, measurements = found
    return UnitDetail(
        **UnitView.model_validate(unit).model_dump(),
        measurements=[
            MeasurementView(
                kind=MeasurementKind(row.kind),
                value=row.value,
                measured_in=MEASURED_IN[MeasurementKind(row.kind)],
                source=row.source,
                valid_from=row.period.lower,
                valid_until=row.period.upper,
            )
            for row in measurements
        ],
    )


@router.get("/units/{unit_id}", operation_id="getUnit", summary="One flat with its measurements")
def get_unit(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_STRUCTURE)], unit_id: uuid.UUID
) -> UnitDetail:
    return _detail(read_unit(uow, unit_id))


@router.put(
    "/units/{unit_id}", operation_id="updateUnit", summary="Correct a flat", responses=CONFLICT
)
def put_unit(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE_STRUCTURE)],
    clock: ClockDep,
    unit_id: uuid.UUID,
    body: UnitChange,
) -> UnitDetail:
    values = body.model_dump(exclude={"version"})
    return _detail(change_unit(uow, clock, unit_id, body.version, values))


@router.post(
    "/units/{unit_id}/measurements",
    status_code=201,
    operation_id="measureUnit",
    summary="Record an area or the water inlets, from a date on",
    responses=CONFLICT,
)
def post_measurement(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE_STRUCTURE)],
    clock: ClockDep,
    unit_id: uuid.UUID,
    body: MeasurementInput,
) -> UnitDetail:
    return _detail(measure_unit(uow, clock, unit_id, NewMeasurement(**body.model_dump())))
