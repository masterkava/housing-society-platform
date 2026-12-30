"""GST on maintenance (section 7.4).

NOT TAX ADVICE. A chartered accountant has to confirm the limit, the rate, and which of the two
disputed methods the society uses (PO-06).
"""

import enum
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from app.modules.billing.domain.money import NOTHING, share_out, to_paisa

RULE_VERSION = "2019-07"
# For each flat and month, and only if the society has to register.
MONTHLY_LIMIT = Decimal("7500.00")
RATE = Decimal(18)
SERVICE_CODE = "999598"


class GstMethod(enum.StrEnum):
    """What is taxed once the limit is passed. The circular of 2019 and a high court disagree."""

    WHOLE = "whole"
    EXCESS = "excess"


@dataclass(frozen=True)
class MonthSoFar:
    """What earlier bills of the same flat and month counted, and how much of it was taxed."""

    counted: Decimal = NOTHING
    taxed: Decimal = NOTHING


@dataclass(frozen=True)
class Assessed:
    # For each month, what this bill adds.
    counted: Sequence[Decimal]
    taxed: Sequence[Decimal]
    # What earlier bills of these months should have taxed, now that the limit is passed.
    late: Sequence[Decimal]

    @property
    def taxable(self) -> Decimal:
        return sum(self.taxed, NOTHING)

    @property
    def taxable_late(self) -> Decimal:
        return sum(self.late, NOTHING)


def assess(amount: Decimal, months: Sequence[MonthSoFar], method: GstMethod) -> Assessed:
    """`amount` is what counts towards the limit in this bill. Every month gets an equal part."""
    counted = share_out(amount, [Fraction(1)] * len(months))
    taxed, late = [], []
    for before, new in zip(months, counted, strict=True):
        total = before.counted + new
        if total <= MONTHLY_LIMIT:
            due = NOTHING
        else:
            due = total if method is GstMethod.WHOLE else total - MONTHLY_LIMIT
        missing = max(due - before.taxed, NOTHING)
        taxed.append(min(missing, new))
        late.append(missing - taxed[-1])
    return Assessed(counted, taxed, late)


@dataclass(frozen=True)
class Tax:
    """Central and state tax are equal. Both parties are in the same state."""

    taxable: Decimal
    central: Decimal
    state: Decimal

    @property
    def total(self) -> Decimal:
        return self.central + self.state


def tax_on(taxable: Decimal) -> Tax:
    half = to_paisa(Fraction(taxable) * Fraction(RATE) / 200)
    return Tax(taxable, half, half)
