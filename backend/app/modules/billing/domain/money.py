"""Rounding that never loses or invents a paisa."""

from collections.abc import Sequence
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from fractions import Fraction

PAISA, RUPEE = Decimal("0.01"), Decimal("1")
NOTHING = Decimal("0.00")


def to_paisa(value: Fraction | Decimal) -> Decimal:
    """Half up, away from zero."""
    exact = Fraction(value)
    sign = -1 if exact < 0 else 1
    paise = (abs(exact) * 100 + Fraction(1, 2)).__floor__()
    return (Decimal(sign * paise) / 100).quantize(PAISA)


def to_rupee(value: Decimal) -> Decimal:
    return value.quantize(RUPEE, ROUND_HALF_UP).quantize(PAISA)


def share_out(total: Decimal, weights: Sequence[Fraction]) -> list[Decimal]:
    """Splits a total so that the parts add up to it. Leftover paise go to the largest remainders,
    and among equal ones to whoever comes first."""
    whole = sum(weights, Fraction(0))
    if whole <= 0:
        raise ValueError("Nothing to share by")
    exact = [Fraction(total) * weight / whole for weight in weights]
    parts = [(Decimal((one * 100).__floor__()) / 100).quantize(PAISA, ROUND_FLOOR) for one in exact]
    left = int((total - sum(parts, NOTHING)) * 100)
    order = sorted(range(len(parts)), key=lambda at: (Fraction(parts[at]) - exact[at], at))
    for at in order[:left]:
        parts[at] += PAISA
    return parts
