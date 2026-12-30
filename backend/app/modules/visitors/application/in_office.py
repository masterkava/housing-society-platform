"""What the office sees of the gate, and how it is set up."""

import enum
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import FieldError, Invalid
from app.core.paging import id_from_cursor
from app.core.records import Stale, created, get_row, touch
from app.modules.access.public import names_of
from app.modules.visitors.application.common import (
    CLOSE_INCIDENT,
    MANAGE_GATE,
    READ_INCIDENTS,
    READ_LOG,
    REPORT_INCIDENT,
    SHIFT,
    NotNow,
    Rule,
    Visit,
    audit,
    describe,
    read_rule,
    require_gate,
)
from app.modules.visitors.domain.visits import OVERRIDES, IncidentKind, NoAnswer, VisitStatus
from app.modules.visitors.infrastructure.tables import Gate, GateEntry, GateRule, Incident
from app.shared.dates import INDIA
from app.shared.labels import sort_key
from app.shared.pagination import Page, encode_cursor

# PO-14. After that nobody sees who came, until the entry is deleted.
SHOWN_FOR = timedelta(days=90)


class Show(enum.StrEnum):
    ALL = "all"
    INSIDE = "inside"
    # Let in on the guard's word, without an answer of the household in the app.
    WITHOUT_ANSWER = "without_answer"


@dataclass(frozen=True)
class LogFilter:
    show: Show = Show.ALL
    unit_id: uuid.UUID | None = None
    day: date | None = None


def list_visits(
    uow: SocietyUnitOfWork,
    clock: Clock,
    chosen: LogFilter,
    *,
    limit: int,
    cursor: str | None = None,
) -> Page[Visit]:
    """Who came, the latest first. Each look is recorded, because it shows how people live."""
    uow.authorise(READ_LOG)
    now = clock.now()
    query = select(GateEntry).where(
        GateEntry.society_id == uow.society_id, GateEntry.created_at > now - SHOWN_FOR
    )
    if chosen.show is Show.INSIDE:
        query = query.where(GateEntry.status == VisitStatus.INSIDE, GateEntry.ended_at.is_(None))
    elif chosen.show is Show.WITHOUT_ANSWER:
        query = query.where(GateEntry.basis.in_(OVERRIDES))
    if chosen.unit_id is not None:
        query = query.where(GateEntry.unit_id == chosen.unit_id)
    if chosen.day is not None:
        begins = datetime.combine(chosen.day, time(), INDIA)
        query = query.where(
            GateEntry.created_at >= begins, GateEntry.created_at < begins + timedelta(days=1)
        )
    if cursor is not None:
        query = query.where(GateEntry.id < id_from_cursor(cursor))
    else:
        audit(uow, clock, "log.read", chosen.unit_id or uow.society_id)
    rows = uow.session.scalars(query.order_by(GateEntry.id.desc()).limit(limit + 1)).all()
    page = rows[:limit]
    return Page(
        describe(uow, clock, page), encode_cursor(page[-1].id) if len(rows) > limit else None
    )


# How the gate works


@dataclass(frozen=True)
class GateSettings:
    rule: Rule
    gates: Sequence[Gate]


def read_settings(uow: SocietyUnitOfWork) -> GateSettings:
    uow.authorise(MANAGE_GATE)
    gates = uow.session.scalars(
        select(Gate)
        .where(Gate.society_id == uow.society_id)
        .order_by(Gate.closed_at.is_not(None), Gate.sort_key)
    ).all()
    return GateSettings(read_rule(uow), gates)


def save_rule(
    uow: SocietyUnitOfWork,
    clock: Clock,
    based_on: int | None,
    no_answer: NoAnswer,
    answer_minutes: int,
) -> None:
    uow.authorise(MANAGE_GATE)
    uow.lock("visitors.gate")
    row = uow.session.scalar(select(GateRule).where(GateRule.society_id == uow.society_id))
    if row is None:
        if based_on is not None:
            raise Stale
        row = GateRule(**created(uow, clock), no_answer=no_answer, answer_minutes=answer_minutes)
        uow.session.add(row)
    else:
        touch(uow, clock, row, based_on or 0)
        row.no_answer, row.answer_minutes = no_answer, answer_minutes
    audit(uow, clock, "rule.saved", row.id)


def add_gate(uow: SocietyUnitOfWork, clock: Clock, name: str) -> Gate:
    uow.authorise(MANAGE_GATE)
    _require_free_name(uow, name, None)
    row = Gate(**created(uow, clock), name=name, sort_key=sort_key(name))
    uow.session.add(row)
    uow.session.flush()
    audit(uow, clock, "gate.added", row.id)
    return row


def change_gate(
    uow: SocietyUnitOfWork,
    clock: Clock,
    gate_id: uuid.UUID,
    based_on: int,
    name: str,
    *,
    in_use: bool,
) -> Gate:
    uow.authorise(MANAGE_GATE)
    row = get_row(uow, Gate, gate_id, lock=True)
    if in_use:
        _require_free_name(uow, name, row.id)
    touch(uow, clock, row, based_on)
    row.name, row.sort_key = name, sort_key(name)
    row.closed_at = None if in_use else row.closed_at or clock.now()
    uow.session.flush()
    audit(uow, clock, "gate.changed", row.id)
    return row


def _require_free_name(uow: SocietyUnitOfWork, name: str, own: uuid.UUID | None) -> None:
    uow.lock("visitors.gate")
    other = uow.session.scalar(
        select(Gate.id).where(
            Gate.society_id == uow.society_id,
            Gate.sort_key == sort_key(name),
            Gate.closed_at.is_(None),
        )
    )
    if other is not None and other != own:
        raise Invalid(fields=[FieldError("body.name", "name_taken", "Already in use")])


# Incidents


@dataclass(frozen=True)
class IncidentDetail:
    row: Incident
    gate: str | None
    reported_by: str | None


def report_incident(
    uow: SocietyUnitOfWork,
    clock: Clock,
    kind: IncidentKind,
    description: str,
    gate_id: uuid.UUID | None,
) -> IncidentDetail:
    uow.authorise(REPORT_INCIDENT)
    require_gate(uow, gate_id)
    row = Incident(**created(uow, clock), gate_id=gate_id, kind=kind, description=description)
    uow.session.add(row)
    uow.session.flush()
    audit(uow, clock, "incident.reported", row.id)
    return _incidents(uow, [row])[0]


def list_reported(uow: SocietyUnitOfWork, clock: Clock) -> list[IncidentDetail]:
    """For guards: what was reported in the present shift, by any of them."""
    uow.authorise(REPORT_INCIDENT)
    rows = uow.session.scalars(
        select(Incident)
        .where(Incident.society_id == uow.society_id, Incident.created_at > clock.now() - SHIFT)
        .order_by(Incident.id.desc())
        .limit(100)
    ).all()
    return _incidents(uow, rows)


def list_incidents(
    uow: SocietyUnitOfWork, *, limit: int, cursor: str | None = None
) -> Page[IncidentDetail]:
    uow.authorise(READ_INCIDENTS)
    query = select(Incident).where(Incident.society_id == uow.society_id)
    if cursor is not None:
        query = query.where(Incident.id < id_from_cursor(cursor))
    rows = uow.session.scalars(query.order_by(Incident.id.desc()).limit(limit + 1)).all()
    page = rows[:limit]
    return Page(_incidents(uow, page), encode_cursor(page[-1].id) if len(rows) > limit else None)


def close_incident(
    uow: SocietyUnitOfWork, clock: Clock, incident_id: uuid.UUID, outcome: str
) -> IncidentDetail:
    uow.authorise(CLOSE_INCIDENT)
    row = get_row(uow, Incident, incident_id, lock=True)
    if row.closed_at is not None:
        raise NotNow
    touch(uow, clock, row, row.version)
    row.outcome, row.closed_at, row.closed_by = outcome, clock.now(), uow.context.actor.user_id
    uow.session.flush()
    audit(uow, clock, "incident.closed", row.id)
    return _incidents(uow, [row])[0]


def _incidents(uow: SocietyUnitOfWork, rows: Sequence[Incident]) -> list[IncidentDetail]:
    people = names_of(uow, {row.created_by for row in rows})
    gates: Mapping[uuid.UUID, str] = {
        row.id: row.name
        for row in uow.session.execute(
            select(Gate.id, Gate.name).where(
                Gate.society_id == uow.society_id,
                Gate.id.in_({row.gate_id for row in rows if row.gate_id}),
            )
        )
    }
    return [
        IncidentDetail(
            row,
            gates.get(row.gate_id) if row.gate_id else None,
            people.get(row.created_by) if row.created_by else None,
        )
        for row in rows
    ]
