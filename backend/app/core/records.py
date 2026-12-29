"""What use cases do with every record that people edit."""

import uuid
from collections.abc import Mapping
from datetime import date
from typing import Any

from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.dialects.postgresql import Range

from app.core.clock import Clock
from app.core.database import Base, SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid, NotFound
from app.core.tables import DatedRow, EditedRow, SocietyRow
from app.shared.identifiers import new_id


class Stale(Conflict):
    code = "resource.changed"
    title = "Somebody else changed this in the meantime. Load it again"


def created(uow: SocietyUnitOfWork, clock: Clock) -> dict[str, Any]:
    """The first values of the columns in `EditedRow`."""
    now, actor = clock.now(), uow.context.actor.user_id
    return {
        "id": new_id(),
        "society_id": uow.society_id,
        "version": 1,
        "created_at": now,
        "created_by": actor,
        "updated_at": now,
        "updated_by": actor,
    }


def touch(uow: SocietyUnitOfWork, clock: Clock, row: EditedRow, based_on: int) -> None:
    if row.version != based_on:
        raise Stale
    row.version += 1
    row.updated_at = clock.now()
    row.updated_by = uow.context.actor.user_id


def apply(row: Base, values: Mapping[str, Any]) -> dict[str, tuple[Any, Any]]:
    """Sets what differs, and returns the old and new value of each."""
    changed = {
        name: (getattr(row, name), value)
        for name, value in values.items()
        if getattr(row, name) != value
    }
    for name, (_, value) in changed.items():
        setattr(row, name, value)
    return changed


def get_row[R: SocietyRow](
    uow: SocietyUnitOfWork, table: type[R], row_id: uuid.UUID, *, lock: bool = False
) -> R:
    """Lock a row before changing it, so that two changes at once cannot both succeed."""
    query = select(table).where(table.society_id == uow.society_id, table.id == row_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    row = uow.session.scalar(query)
    if row is None:
        raise NotFound
    return row


# Rows that hold for a period


def dated(
    uow: SocietyUnitOfWork, clock: Clock, start: date | None, end: date | None = None
) -> dict[str, Any]:
    """The first values of the columns in `DatedRow`."""
    if start is not None and end is not None and end <= start:
        raise Invalid(fields=[FieldError("body.until", "before_start", "Choose a later day")])
    return {
        "id": new_id(),
        "society_id": uow.society_id,
        "period": Range(start, end),
        "created_at": clock.now(),
        "created_by": uow.context.actor.user_id,
    }


def holds_on(table: type[DatedRow], society_id: uuid.UUID, day: date) -> ColumnElement[bool]:
    return and_(
        table.society_id == society_id,
        table.superseded_at.is_(None),
        table.period.contains(day),
    )


def not_over(table: type[DatedRow], society_id: uuid.UUID, day: date) -> ColumnElement[bool]:
    """Holds on that day, or starts later."""
    return and_(
        table.society_id == society_id,
        table.superseded_at.is_(None),
        func.coalesce(func.upper(table.period), date.max) > day,
    )


def end_row(clock: Clock, row: DatedRow, day: date, field: str = "body.on") -> None:
    """`day` is the first day on which it no longer holds. What ends on the day it began was
    entered by mistake, so it is marked superseded and never held."""
    start, end = row.period.lower, row.period.upper
    if start is not None and day < start:
        raise Invalid(fields=[FieldError(field, "before_start", "Choose a later day")])
    if start == day:
        row.superseded_at = clock.now()
    elif end is None or day < end:
        row.period = Range(start, day)
