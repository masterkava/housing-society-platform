import uuid
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import ColumnElement, and_, select, tuple_
from sqlalchemy.dialects.postgresql import Range

from app.core.access import Scope
from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid
from app.core.fields import contains
from app.core.paging import key_from_cursor
from app.core.records import apply, created, get_row, touch
from app.modules.audit.public import Change, record_audit, text_changes
from app.modules.society.application.structure import (
    MANAGE_STRUCTURE,
    READ_STRUCTURE,
    nodes_below,
    require_node,
)
from app.modules.society.domain.structure import MeasurementKind, UnitKind
from app.modules.society.infrastructure.tables import Unit, UnitMeasurement
from app.shared.identifiers import new_id
from app.shared.labels import sort_key
from app.shared.pagination import Page, encode_key_cursor


class LabelTaken(Conflict):
    code = "society.label_taken"
    title = "Some of these flats exist already"


class UnitEnded(Conflict):
    code = "society.unit_ended"
    title = "This flat no longer exists"


@dataclass(frozen=True)
class NewUnit:
    label: str
    kind: UnitKind = UnitKind.FLAT
    node_id: uuid.UUID | None = None
    floor_label: str | None = None
    construction_cost: Decimal | None = None


@dataclass(frozen=True)
class NewMeasurement:
    kind: MeasurementKind
    value: Decimal
    source: str
    valid_from: date


@dataclass(frozen=True)
class UnitFilter:
    node_id: uuid.UUID | None = None
    search: str | None = None
    include_ended: bool = False


def list_units(
    uow: SocietyUnitOfWork, chosen: UnitFilter, *, limit: int, cursor: str | None = None
) -> Page[Unit]:
    """Sorted by label. Somebody appointed for one building may list that building."""
    uow.authorise(READ_STRUCTURE, Scope("node", chosen.node_id) if chosen.node_id else None)
    return find_units(uow, chosen, limit=limit, cursor=cursor)


def find_units(
    uow: SocietyUnitOfWork, chosen: UnitFilter, *, limit: int, cursor: str | None = None
) -> Page[Unit]:
    """For use cases of other modules, which have checked their own permission."""
    query = select(Unit).where(Unit.society_id == uow.society_id)
    if chosen.node_id is not None:
        query = query.where(Unit.node_id.in_(nodes_below(uow, chosen.node_id)))
    if chosen.search:
        query = query.where(Unit.label.ilike(contains(chosen.search)))
    if not chosen.include_ended:
        query = query.where(Unit.ended_on.is_(None))
    if cursor is not None:
        query = query.where(tuple_(Unit.sort_key, Unit.id) > key_from_cursor(cursor))
    rows = uow.session.scalars(query.order_by(Unit.sort_key, Unit.id).limit(limit + 1)).all()
    page = rows[:limit]
    last = page[-1] if len(rows) > limit else None
    return Page(page, encode_key_cursor(last.sort_key, last.id) if last else None)


def read_unit(uow: SocietyUnitOfWork, unit_id: uuid.UUID) -> tuple[Unit, Sequence[UnitMeasurement]]:
    uow.authorise(READ_STRUCTURE, Scope("unit", unit_id))
    unit = get_row(uow, Unit, unit_id)
    return unit, _measurements(uow, unit.id)


def _measurements(uow: SocietyUnitOfWork, unit_id: uuid.UUID) -> Sequence[UnitMeasurement]:
    """Those in force, the newest of each kind first."""
    return uow.session.scalars(
        select(UnitMeasurement)
        .where(
            UnitMeasurement.society_id == uow.society_id,
            UnitMeasurement.unit_id == unit_id,
            UnitMeasurement.superseded_at.is_(None),
        )
        .order_by(UnitMeasurement.kind, UnitMeasurement.period.desc())
    ).all()


def current_unit(uow: SocietyUnitOfWork, unit_id: uuid.UUID, *, lock: bool = False) -> Unit:
    """For changes that only make sense while the unit exists."""
    unit = get_row(uow, Unit, unit_id, lock=lock)
    if unit.ended_on is not None:
        raise UnitEnded
    return unit


@dataclass(frozen=True)
class KnownUnit:
    id: uuid.UUID
    label: str
    sort_key: str
    node_id: uuid.UUID | None
    floor_label: str | None


def _known(uow: SocietyUnitOfWork, condition: ColumnElement[bool]) -> list[KnownUnit]:
    rows = uow.session.execute(
        select(Unit.id, Unit.label, Unit.sort_key, Unit.node_id, Unit.floor_label).where(
            Unit.society_id == uow.society_id, condition
        )
    )
    return [KnownUnit(*row) for row in rows]


def known_units(uow: SocietyUnitOfWork, ids: Collection[uuid.UUID]) -> dict[uuid.UUID, KnownUnit]:
    return {unit.id: unit for unit in _known(uow, Unit.id.in_(ids))}


def units_by_key(uow: SocietyUnitOfWork, keys: Collection[str]) -> dict[str, KnownUnit]:
    """Current units by the sort key of their label."""
    found = _known(uow, and_(Unit.ended_on.is_(None), Unit.sort_key.in_(keys)))
    return {unit.sort_key: unit for unit in found}


def add_units(uow: SocietyUnitOfWork, clock: Clock, new: Sequence[NewUnit]) -> list[Unit]:
    """All or none, so that a mistake in one label does not leave half a building."""
    uow.authorise(MANAGE_STRUCTURE)
    return insert_units(uow, clock, new)


def insert_units(uow: SocietyUnitOfWork, clock: Clock, new: Sequence[NewUnit]) -> list[Unit]:
    """Without a check of its own, for the register import."""
    uow.lock("structure")
    for node_id in {unit.node_id for unit in new} - {None}:
        assert node_id is not None  # noqa: S101  # for the type checker
        require_node(uow, node_id)
    keys = [sort_key(unit.label) for unit in new]
    taken = labels_in_use(uow, keys) | {key for key, times in Counter(keys).items() if times > 1}
    if taken:
        raise LabelTaken(
            fields=[
                FieldError(f"body.items.{position}.label", "label_taken", "Already in use")
                for position, key in enumerate(keys)
                if key in taken
            ]
        )
    units = [
        Unit(
            **created(uow, clock),
            node_id=unit.node_id,
            kind=unit.kind,
            label=unit.label,
            sort_key=key,
            floor_label=unit.floor_label,
            construction_cost=unit.construction_cost,
        )
        for unit, key in zip(new, keys, strict=True)
    ]
    uow.session.add_all(units)
    uow.session.flush()
    for unit in units:
        _audit(uow, clock, unit.id, "created", {"label": Change(None, unit.label)})
    return units


def labels_in_use(uow: SocietyUnitOfWork, keys: Collection[str]) -> set[str]:
    return set(
        uow.session.scalars(
            select(Unit.sort_key).where(
                Unit.society_id == uow.society_id,
                Unit.ended_on.is_(None),
                Unit.sort_key.in_(keys),
            )
        )
    )


def change_unit(
    uow: SocietyUnitOfWork,
    clock: Clock,
    unit_id: uuid.UUID,
    based_on: int,
    values: Mapping[str, Any],
) -> tuple[Unit, Sequence[UnitMeasurement]]:
    uow.authorise(MANAGE_STRUCTURE)
    uow.lock("structure")
    unit = current_unit(uow, unit_id)
    touch(uow, clock, unit, based_on)
    if values["node_id"] is not None and values["node_id"] != unit.node_id:
        require_node(uow, values["node_id"])
    key = sort_key(values["label"])
    if key != unit.sort_key and labels_in_use(uow, [key]):
        raise LabelTaken(fields=[FieldError("body.label", "label_taken", "Already in use")])
    changed = apply(unit, values)
    unit.sort_key = key
    _audit(uow, clock, unit.id, "updated", text_changes(changed))
    return unit, _measurements(uow, unit.id)


def measure_unit(
    uow: SocietyUnitOfWork, clock: Clock, unit_id: uuid.UUID, new: NewMeasurement
) -> tuple[Unit, Sequence[UnitMeasurement]]:
    """Holds from its date on. What it replaces is kept."""
    uow.authorise(MANAGE_STRUCTURE)
    unit = current_unit(uow, unit_id, lock=True)
    insert_measurement(uow, clock, unit.id, new)
    return unit, _measurements(uow, unit.id)


def insert_measurement(
    uow: SocietyUnitOfWork, clock: Clock, unit_id: uuid.UUID, new: NewMeasurement
) -> None:
    replaced = Range(new.valid_from, None)
    for row in uow.session.scalars(
        select(UnitMeasurement).where(
            UnitMeasurement.society_id == uow.society_id,
            UnitMeasurement.unit_id == unit_id,
            UnitMeasurement.kind == new.kind,
            UnitMeasurement.superseded_at.is_(None),
            UnitMeasurement.period.op("&&")(replaced),
        )
    ).all():
        if row.period.lower is not None and row.period.lower >= new.valid_from:
            row.superseded_at = clock.now()
        else:
            row.period = Range(row.period.lower, new.valid_from)
    uow.session.flush()
    uow.session.add(
        UnitMeasurement(
            id=new_id(),
            society_id=uow.society_id,
            unit_id=unit_id,
            kind=new.kind,
            value=new.value,
            source=new.source,
            period=replaced,
            created_at=clock.now(),
            created_by=uow.context.actor.user_id,
        )
    )
    uow.session.flush()
    _audit(uow, clock, unit_id, "measured", {new.kind: Change(None, f"{new.value.normalize():f}")})


def insert_first_areas(
    uow: SocietyUnitOfWork,
    clock: Clock,
    kind: MeasurementKind,
    source: str,
    areas: Mapping[uuid.UUID, Decimal],
) -> set[uuid.UUID]:
    """For the register import. They hold from the beginning, so that every bill finds them.

    Changes nothing where another area of this kind is known, and returns those flats."""
    known: dict[uuid.UUID, Decimal] = {}
    for row in uow.session.scalars(
        select(UnitMeasurement)
        .where(
            UnitMeasurement.society_id == uow.society_id,
            UnitMeasurement.unit_id.in_(areas),
            UnitMeasurement.kind == kind,
            UnitMeasurement.superseded_at.is_(None),
        )
        .order_by(UnitMeasurement.period)
    ):
        known[row.unit_id] = row.value
    new = {unit_id: value for unit_id, value in areas.items() if unit_id not in known}
    uow.session.add_all(
        UnitMeasurement(
            id=new_id(),
            society_id=uow.society_id,
            unit_id=unit_id,
            kind=kind,
            value=value,
            source=source,
            period=Range(None, None),
            created_at=clock.now(),
            created_by=uow.context.actor.user_id,
        )
        for unit_id, value in new.items()
    )
    uow.session.flush()
    for unit_id, value in new.items():
        _audit(uow, clock, unit_id, "measured", {kind: Change(None, f"{value.normalize():f}")})
    return {unit_id for unit_id, value in known.items() if value != areas[unit_id]}


def end_unit(uow: SocietyUnitOfWork, clock: Clock, unit: Unit, day: date, reason: str) -> None:
    """The register module calls this after it has closed what belongs to the unit."""
    if unit.started_on is not None and day < unit.started_on:
        raise Invalid(fields=[FieldError("body.ended_on", "before_start", "Choose a later day")])
    touch(uow, clock, unit, unit.version)
    unit.ended_on = day
    _audit(uow, clock, unit.id, "ended", {"ended_on": Change(None, str(day))}, reason)


def _audit(
    uow: SocietyUnitOfWork,
    clock: Clock,
    unit_id: uuid.UUID,
    what: str,
    changes: Mapping[str, Change],
    reason: str | None = None,
) -> None:
    record_audit(
        uow,
        clock,
        action=f"society.unit.{what}",
        object_type="society.unit",
        object_id=unit_id,
        changes=changes,
        reason=reason,
    )
