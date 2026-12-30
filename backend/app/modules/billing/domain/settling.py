"""Which dues a payment settles, and how much of each (section 8.3)."""

import enum
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from fractions import Fraction

from app.modules.billing.domain.money import NOTHING, share_out


class Order(enum.StrEnum):
    """Within one due. The oldest due always comes first."""

    PRINCIPAL_FIRST = "principal_first"
    INTEREST_FIRST = "interest_first"


@dataclass(frozen=True)
class Unpaid:
    component_id: uuid.UUID
    item_id: uuid.UUID
    due_on: date
    kind: str
    fund_id: uuid.UUID
    amount: Decimal


@dataclass(frozen=True)
class Settled:
    component_id: uuid.UUID
    fund_id: uuid.UUID
    amount: Decimal


def settle(amount: Decimal, dues: Sequence[Unpaid], order: Order) -> tuple[list[Settled], Decimal]:
    """What is settled, and what is left over. Tax goes together with the principal. A part payment
    is spread over the components in proportion to what is unpaid."""
    found: list[Settled] = []
    for group in _groups(dues, order):
        if amount <= 0:
            break
        owed = sum((one.amount for one in group), NOTHING)
        used = min(amount, owed)
        parts = (
            [one.amount for one in group]
            if used == owed
            else share_out(used, [Fraction(one.amount) for one in group])
        )
        found += [
            Settled(one.component_id, one.fund_id, part)
            for one, part in zip(group, parts, strict=True)
            if part
        ]
        amount -= used
    return found, amount


def _groups(dues: Sequence[Unpaid], order: Order) -> list[list[Unpaid]]:
    interest_last = order is Order.PRINCIPAL_FIRST
    groups: dict[tuple[date, uuid.UUID, bool], list[Unpaid]] = {}
    for one in dues:
        if one.amount > 0:
            later = (one.kind == "interest") == interest_last
            groups.setdefault((one.due_on, one.item_id, later), []).append(one)
    return [groups[key] for key in sorted(groups)]
