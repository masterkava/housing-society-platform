"""How a module offers its old records for deletion. The `privacy` module decides when (ADR-053)."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast

from sqlalchemy import ColumnElement, CursorResult, delete, func, select

from app.core.database import SocietyUnitOfWork
from app.core.tables import IdempotencyKey, SocietyRow

type Table = type[SocietyRow] | type[IdempotencyKey]


@dataclass(frozen=True)
class OldRecords:
    """One kind of data that a society may let the program delete.

    `count` runs as `app` and shows people what would go. `delete` runs as the `retention` role,
    takes at most the given number of each record, and returns how many went.
    """

    kind: str
    count: Callable[[SocietyUnitOfWork, datetime], int]
    delete: Callable[[SocietyUnitOfWork, datetime, int], int]


def count_rows(uow: SocietyUnitOfWork, table: Table, *which: ColumnElement[bool]) -> int:
    query = select(func.count(table.id)).where(table.society_id == uow.society_id, *which)
    return uow.session.scalar(query) or 0


def delete_rows(
    uow: SocietyUnitOfWork, table: Table, limit: int | None, *which: ColumnElement[bool]
) -> int:
    """The role may read only the columns that say how old a row is, so nothing is loaded."""
    chosen = select(table.id).where(table.society_id == uow.society_id, *which).limit(limit)
    done = uow.session.execute(
        delete(table).where(table.society_id == uow.society_id, table.id.in_(chosen)),
        execution_options={"synchronize_session": False},
    )
    return cast(CursorResult[Any], done).rowcount


def _answers(before: datetime) -> ColumnElement[bool]:
    return IdempotencyKey.expires_at < before


# The answers kept for a repeated tap hold what the screen showed, names included.
OLD_ANSWERS = OldRecords(
    "technical",
    lambda uow, before: count_rows(uow, IdempotencyKey, _answers(before)),
    lambda uow, before, limit: delete_rows(uow, IdempotencyKey, limit, _answers(before)),
)
