"""What use cases do with every record that people edit."""

import uuid
from collections.abc import Mapping
from typing import Any

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import Base, SocietyUnitOfWork
from app.core.errors import Conflict, NotFound
from app.core.tables import EditedRow, SocietyRow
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
