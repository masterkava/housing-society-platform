"""What flats owe according to the society's own list.

Whoever brings the list in has nothing to do with the books. So this is only a note for the
accountant, who takes it into the opening balances or not (ADR-048).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import FieldError, Invalid
from app.core.records import created, touch
from app.modules.billing.infrastructure.tables import BroughtDue, OpeningBalance
from app.modules.property.public import OldDues
from app.modules.society.public import known_units


@dataclass(frozen=True)
class Brought:
    flat: str
    principal: Decimal
    interest: Decimal
    advance: Decimal
    since: date | None


def _status(uow: SocietyUnitOfWork, *, lock: bool = False) -> str | None:
    query = select(OpeningBalance.status).where(OpeningBalance.society_id == uow.society_id)
    return uow.session.scalar(query.with_for_update(read=True) if lock else query)


def keep_old_dues(uow: SocietyUnitOfWork, clock: Clock, dues: Sequence[OldDues]) -> None:
    """Part of the register import, which has checked its own permission."""
    uow.lock("billing-opening")
    if _status(uow, lock=True) not in (None, "draft"):
        # Nobody would look at them any more.
        raise Invalid(fields=[FieldError("body.rows", "opening_closed", "The books have begun")])
    known = {
        row.unit_id: row
        for row in uow.session.scalars(
            select(BroughtDue).where(
                BroughtDue.society_id == uow.society_id,
                BroughtDue.unit_id.in_([due.unit_id for due in dues]),
            )
        )
    }
    for due in dues:
        row = known.get(due.unit_id)
        if row is None:
            row = BroughtDue(**created(uow, clock), unit_id=due.unit_id)
            uow.session.add(row)
        else:
            touch(uow, clock, row, row.version)
        row.principal, row.interest, row.advance = due.principal, due.interest, due.advance
        row.since = due.since
    uow.session.flush()


def list_brought(uow: SocietyUnitOfWork) -> list[Brought]:
    """For the opening balances, as long as they can still be used. Sorted like the flats."""
    if _status(uow) == "posted":
        return []
    rows = uow.session.scalars(
        select(BroughtDue).where(BroughtDue.society_id == uow.society_id)
    ).all()
    units = known_units(uow, {row.unit_id for row in rows})
    return [
        Brought(units[row.unit_id].label, row.principal, row.interest, row.advance, row.since)
        for row in sorted(rows, key=lambda row: units[row.unit_id].sort_key)
    ]
