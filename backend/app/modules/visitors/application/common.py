"""What the gate, the households and the office share."""

import re
import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict
from app.core.records import get_row
from app.modules.access.public import names_of
from app.modules.audit.public import record_audit
from app.modules.people.public import known_parties
from app.modules.property.public import HouseholdNow, households_now
from app.modules.society.public import known_units, present_nodes
from app.modules.visitors.domain.visits import NoAnswer
from app.modules.visitors.infrastructure.helper_tables import HelperFlat
from app.modules.visitors.infrastructure.tables import Gate, GateEntry, GateRule, Pass

RECORD = "visitors.entry.record"
READ_LOG = "visitors.entry.read"
MANAGE_GATE = "visitors.gate.manage"
AT_HOME = "visitors.household.manage"
READ_OWN = "visitors.own.read"
REPORT_INCIDENT = "visitors.incident.report"
READ_INCIDENTS = "visitors.incident.read"
CLOSE_INCIDENT = "visitors.incident.close"

# What a guard still sees after it is over. Shifts come with the staff module.
SHIFT = timedelta(hours=12)


class NotNow(Conflict):
    code = "visitors.not_now"
    title = "Something else happened to this visitor in the meantime"


class GateClosed(Conflict):
    code = "visitors.gate_closed"
    title = "This gate is no longer in use"


@dataclass(frozen=True)
class Rule:
    no_answer: NoAnswer = NoAnswer.CALL
    answer_minutes: int = 3
    version: int | None = None


def read_rule(uow: SocietyUnitOfWork) -> Rule:
    row = uow.session.scalar(select(GateRule).where(GateRule.society_id == uow.society_id))
    return Rule(NoAnswer(row.no_answer), row.answer_minutes, row.version) if row else Rule()


def open_gates(uow: SocietyUnitOfWork) -> Sequence[Gate]:
    return uow.session.scalars(
        select(Gate)
        .where(Gate.society_id == uow.society_id, Gate.closed_at.is_(None))
        .order_by(Gate.sort_key)
    ).all()


def require_gate(uow: SocietyUnitOfWork, gate_id: uuid.UUID | None) -> None:
    if gate_id is not None and get_row(uow, Gate, gate_id).closed_at is not None:
        raise GateClosed


def plate(number: str | None) -> str | None:
    """As the register of vehicles writes it."""
    return re.sub(r"[^A-Z0-9]", "", number.upper()) or None if number else None


@dataclass(frozen=True)
class Place:
    """How a flat is called on screen, and who lives there now."""

    unit_label: str
    building: str | None
    host: str | None


@dataclass(frozen=True)
class Visit:
    row: GateEntry
    place: Place | None
    gate: str | None
    # The guard, and whoever answered.
    recorded_by: str | None
    answered_by: str | None


@dataclass(frozen=True)
class Expected:
    row: Pass
    place: Place


def places_of(
    uow: SocietyUnitOfWork, clock: Clock, rows: Collection[GateEntry | Pass | HelperFlat]
) -> dict[uuid.UUID, Place]:
    """By the id of the row. The host is left out once the household has moved out."""
    units = known_units(uow, {row.unit_id for row in rows if row.unit_id})
    buildings = {node.id: node.name for node in present_nodes(uow)}
    hosts = host_names(
        uow,
        households_now(
            uow, clock, occupancy_ids={row.occupancy_id for row in rows if row.occupancy_id}
        ),
    )
    found = {}
    for row in rows:
        if row.unit_id is None:
            continue
        unit = units[row.unit_id]
        building = buildings.get(unit.node_id) if unit.node_id else None
        host = hosts.get(row.occupancy_id) if row.occupancy_id else None
        found[row.id] = Place(unit.label, building, host)
    return found


def host_names(uow: SocietyUnitOfWork, homes: Collection[HouseholdNow]) -> dict[uuid.UUID, str]:
    names = known_parties(uow, {home.host for home in homes})
    return {
        home.occupancy_id: names[home.host].display_name for home in homes if home.host in names
    }


def describe(uow: SocietyUnitOfWork, clock: Clock, rows: Sequence[GateEntry]) -> list[Visit]:
    places = places_of(uow, clock, rows)
    people = names_of(uow, {one for row in rows for one in (row.created_by, row.answered_by)})
    gate_ids = {row.gate_id for row in rows if row.gate_id}
    gates = {
        row.id: row.name
        for row in uow.session.execute(
            select(Gate.id, Gate.name).where(
                Gate.society_id == uow.society_id, Gate.id.in_(gate_ids)
            )
        )
    }
    return [
        Visit(
            row,
            places.get(row.id),
            gates.get(row.gate_id) if row.gate_id else None,
            people.get(row.created_by) if row.created_by else None,
            people.get(row.answered_by) if row.answered_by else None,
        )
        for row in rows
    ]


def audit(
    uow: SocietyUnitOfWork,
    clock: Clock,
    what: str,
    object_id: uuid.UUID,
    reason: str | None = None,
) -> None:
    """Never with the name of a visitor. The entry itself has it, for a shorter time."""
    record_audit(
        uow,
        clock,
        action=f"visitors.{what}",
        object_type=f"visitors.{what.partition('.')[0]}",
        object_id=object_id,
        reason=reason,
    )
