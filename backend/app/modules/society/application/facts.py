"""What a charge can depend on: the flats as they were on one day."""

import uuid
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.core.database import SocietyUnitOfWork
from app.modules.society.infrastructure.tables import StructureNode, Unit, UnitMeasurement


@dataclass(frozen=True)
class UnitOnDay:
    id: uuid.UUID
    label: str
    sort_key: str
    kind: str
    # The building and everything around it.
    nodes: frozenset[uuid.UUID]
    has_lift: bool
    construction_cost: Decimal | None
    measures: Mapping[str, Decimal]


def units_on(uow: SocietyUnitOfWork, day: date) -> list[UnitOnDay]:
    """For use cases of other modules, which have checked their own permission. Sorted by label."""
    nodes = {
        node.id: node
        for node in uow.session.scalars(
            select(StructureNode).where(StructureNode.society_id == uow.society_id)
        )
    }
    measures: dict[uuid.UUID, dict[str, Decimal]] = defaultdict(dict)
    for row in uow.session.scalars(
        select(UnitMeasurement).where(
            UnitMeasurement.society_id == uow.society_id,
            UnitMeasurement.superseded_at.is_(None),
            UnitMeasurement.period.contains(day),
        )
    ):
        measures[row.unit_id][row.kind] = row.value
    units = uow.session.scalars(
        select(Unit)
        .where(
            Unit.society_id == uow.society_id,
            Unit.started_on.is_(None) | (Unit.started_on <= day),
            Unit.ended_on.is_(None) | (Unit.ended_on > day),
        )
        .order_by(Unit.sort_key, Unit.id)
    )
    found = []
    for unit in units:
        around = _around(unit.node_id, nodes)
        found.append(
            UnitOnDay(
                unit.id,
                unit.label,
                unit.sort_key,
                unit.kind,
                frozenset(node.id for node in around),
                any(node.has_lift for node in around),
                unit.construction_cost,
                measures[unit.id],
            )
        )
    return found


def _around(
    node_id: uuid.UUID | None, nodes: Mapping[uuid.UUID, StructureNode]
) -> list[StructureNode]:
    found = []
    while node_id is not None:
        found.append(nodes[node_id])
        node_id = nodes[node_id].parent_id
    return found
