"""What a vendor's bill comes to: tax, tax kept back, retention, and each fund's part of it."""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

ZERO, PAISA, RUPEE = Decimal("0.00"), Decimal("0.01"), Decimal("1")
# A bill may be rounded to the rupee.
MOST_ROUNDING = Decimal("1.00")


@dataclass(frozen=True)
class BillLine:
    account_id: uuid.UUID
    fund_id: uuid.UUID
    amount: Decimal
    gst_rate: Decimal = ZERO
    # The society may set this tax off against its own.
    claim_gst: bool = False
    description: str | None = None
    cost_centre_id: uuid.UUID | None = None

    @property
    def gst(self) -> Decimal:
        return (self.amount * self.gst_rate / 100).quantize(PAISA, ROUND_HALF_UP)

    @property
    def cost(self) -> Decimal:
        """What it costs the society."""
        return self.amount + (ZERO if self.claim_gst else self.gst)


@dataclass(frozen=True)
class Withheld:
    rate: Decimal
    # Of earlier bills this year, from which nothing was kept back.
    earlier: Decimal = ZERO


@dataclass(frozen=True)
class Figures:
    taxable: Decimal
    gst: Decimal
    rounding: Decimal
    # As it is written on the bill.
    total: Decimal
    tds_base: Decimal
    tds: Decimal
    retention: Decimal
    advance_used: Decimal
    payable: Decimal


def part_of(total: Decimal, weights: Sequence[Decimal]) -> list[Decimal]:
    """Splits a total by weight. The last part takes what rounding leaves."""
    whole, given, seen, parts = Fraction(sum(weights, ZERO)), ZERO, Fraction(0), []
    for weight in weights:
        seen += Fraction(weight)
        until = Decimal(int(Fraction(total) * seen / whole * 100)) / 100 if whole else ZERO
        parts.append((until - given).quantize(PAISA))
        given = until
    return parts


def billed(lines: Sequence[BillLine], *, reverse_charge: bool) -> Decimal:
    """Before rounding. Under reverse charge the vendor does not ask for the tax."""
    return sum((one.amount + (ZERO if reverse_charge else one.gst) for one in lines), ZERO)


def work_out(
    lines: Sequence[BillLine],
    total: Decimal,
    *,
    reverse_charge: bool = False,
    withheld: Withheld | None = None,
    retention: Decimal = ZERO,
    advances: Sequence[tuple[Decimal, bool]] = (),
) -> Figures:
    """`advances` are what is left of each, and whether tax was kept back from it. They are used in
    this order, and tax is not kept back twice for the same money."""
    taxable = sum((one.amount for one in lines), ZERO)

    def tds_on(base: Decimal) -> Decimal:
        if withheld is None:
            return ZERO
        return (base * withheld.rate / 100).quantize(RUPEE, ROUND_HALF_UP).quantize(PAISA)

    def with_advance(used: Decimal) -> tuple[Decimal, Decimal]:
        left, taxed = used, ZERO
        for amount, was_taxed in advances:
            part = min(left, amount)
            left -= part
            taxed += part if was_taxed else ZERO
        base = max(taxable - taxed, ZERO) + (withheld.earlier if withheld else ZERO)
        return base, tds_on(base)

    used = min(sum((amount for amount, _ in advances), ZERO), max(total - retention, ZERO))
    base, tds = with_advance(used)
    # Using less of an advance raises the tax, which in turn leaves less to use it on.
    while used > 0 and used + retention + tds > total:
        used = max(total - retention - tds, ZERO)
        base, tds = with_advance(used)
    if withheld is None:
        base = ZERO
    return Figures(
        taxable=taxable,
        gst=sum((one.gst for one in lines), ZERO),
        rounding=total - billed(lines, reverse_charge=reverse_charge),
        total=total,
        tds_base=base,
        tds=tds,
        retention=retention,
        advance_used=used,
        payable=total - retention - tds - used,
    )


@dataclass(frozen=True)
class FundPart:
    total: Decimal
    tds: Decimal
    retention: Decimal

    @property
    def payable(self) -> Decimal:
        """Before advances."""
        return self.total - self.tds - self.retention


def by_fund(
    lines: Sequence[BillLine], figures: Figures, *, reverse_charge: bool
) -> dict[uuid.UUID, FundPart]:
    """What each fund owes the vendor. Rounding goes with the largest."""
    owed: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for one in lines:
        owed[one.fund_id] += one.amount + (ZERO if reverse_charge else one.gst)
    largest = max(owed, key=lambda fund: owed[fund])
    owed[largest] += figures.rounding
    weights = list(owed.values())
    tds, retention = part_of(figures.tds, weights), part_of(figures.retention, weights)
    return {
        fund: FundPart(total, tds[at], retention[at])
        for at, (fund, total) in enumerate(owed.items())
    }


def take(wanted: Decimal, available: Sequence[Decimal]) -> list[Decimal]:
    """Uses the first up, then the next."""
    parts = []
    for one in available:
        parts.append(min(wanted, one))
        wanted -= parts[-1]
    return parts
