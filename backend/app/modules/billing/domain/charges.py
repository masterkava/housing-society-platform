"""How a charge is calculated for each flat (FINANCIAL_ARCHITECTURE.md section 7.1).

There is no formula language. A new method is added here, with tests, when a society needs it.
"""

import enum
import itertools
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from app.modules.billing.domain.money import share_out, to_paisa

Amount = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]
Rate = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=6)]
Measure = Literal[
    "carpet",
    "built_up",
    "super_built_up",
    "private",
    "undivided_share",
    "water_inlets_15_mm",
    "water_inlets_20_mm",
    "water_inlets_25_mm",
]


class Purpose(enum.StrEnum):
    """What a charge is for. State rules name some of these."""

    SERVICE = "service"
    WATER = "water"
    PARKING = "parking"
    SINKING_FUND = "sinking_fund"
    REPAIR_FUND = "repair_fund"
    MAJOR_REPAIR = "major_repair"
    NON_OCCUPANCY = "non_occupancy"
    OTHER = "other"


class Per(enum.StrEnum):
    """What the stated amount covers. A bill for three months then has three times a month."""

    MONTH = "month"
    YEAR = "year"
    BILL = "bill"


class _Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Fixed(_Rule):
    """The same amount for every flat."""

    method: Literal["fixed"]
    amount: Amount


class Weight(_Rule):
    measure: Measure
    factor: Rate = Decimal(1)


class Shared(_Rule):
    """A total that the flats share, equally or by weight."""

    method: Literal["shared"]
    total: Amount
    weights: Annotated[list[Weight], Field(max_length=8)] = Field(
        default=[], description="Empty: equally. Otherwise each measure counts times its factor"
    )


class ByArea(_Rule):
    method: Literal["area"]
    rate: Rate
    measure: Measure


class Band(_Rule):
    up_to: Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=3)] | None = Field(
        default=None, description="Left out in the last band, which has no end"
    )
    rate: Amount


class ByQuantity(_Rule):
    """A fixed part and a rate for each unit of something. Each band prices what falls in it."""

    method: Literal["quantity"]
    fixed: Amount = Decimal(0)
    counted: Literal[
        "reading", "parking_slots", "covered_parking", "open_parking", "cars", "two_wheelers"
    ] = Field(description="`reading` is typed for every bill, for example from a water meter")
    bands: Annotated[list[Band], Field(min_length=1, max_length=10)]


class Percentage(_Rule):
    method: Literal["percentage"]
    percent: Annotated[Decimal, Field(gt=0, le=100, max_digits=9, decimal_places=6)]
    of_head_id: uuid.UUID | None = Field(
        default=None, description="Another charge. Left out: the construction cost of the flat"
    )


class ListedAmount(_Rule):
    unit_id: uuid.UUID
    amount: Amount


class Listed(_Rule):
    """An amount for each flat, for example for a levy that a meeting decided."""

    method: Literal["listed"]
    amounts: Annotated[list[ListedAmount], Field(min_length=1, max_length=5000)]


Rule = Annotated[
    Fixed | Shared | ByArea | ByQuantity | Percentage | Listed, Field(discriminator="method")
]
_RULE: TypeAdapter[Rule] = TypeAdapter(Rule)


class AppliesTo(_Rule):
    """Which flats pay. Everything that is given must be true."""

    node_ids: Annotated[list[uuid.UUID], Field(max_length=100)] = Field(
        default=[], description="Buildings, each with what is inside it"
    )
    unit_kinds: Annotated[
        list[Literal["flat", "villa", "row_house", "shop", "office"]], Field(max_length=5)
    ] = []
    occupancy: Literal["let", "owner_occupied", "vacant"] | None = None
    only_with_lift: bool = False


def read_rule(stored: Mapping[str, Any]) -> Rule:
    return _RULE.validate_python(stored)


@dataclass(frozen=True)
class UnitFacts:
    """A flat as it was on the first day of the period."""

    id: uuid.UUID
    label: str
    sort_key: str
    kind: str
    # The building and everything around it.
    nodes: frozenset[uuid.UUID] = frozenset()
    has_lift: bool = False
    # `owner_occupied`, `let` or `vacant`.
    occupancy: str = "vacant"
    construction_cost: Decimal | None = None
    measures: Mapping[str, Decimal] = field(default_factory=dict)
    counts: Mapping[str, int] = field(default_factory=dict)


def pays(rule: AppliesTo, unit: UnitFacts) -> bool:
    return (
        (not rule.node_ids or not unit.nodes.isdisjoint(rule.node_ids))
        and (not rule.unit_kinds or unit.kind in rule.unit_kinds)
        and (rule.occupancy is None or unit.occupancy == rule.occupancy)
        and (unit.has_lift or not rule.only_with_lift)
    )


@dataclass(frozen=True)
class Charge:
    """An amount and how it came about. With a problem there is no amount yet."""

    amount: Decimal | None
    inputs: Mapping[str, str | None]
    problem: str | None = None


def times(per: Per, months: int) -> Fraction:
    return {Per.MONTH: Fraction(months), Per.YEAR: Fraction(months, 12), Per.BILL: Fraction(1)}[per]


def calculate(
    rule: Rule,
    per: Per,
    months: int,
    units: Sequence[UnitFacts],
    *,
    readings: Mapping[uuid.UUID, Decimal],
    base: Mapping[uuid.UUID, Decimal],
) -> dict[uuid.UUID, Charge]:
    """For the flats that pay, in the order of their labels. `base` holds the amounts of the charge
    that a percentage is taken of. A flat that is not in the answer has nothing to pay."""
    factor = times(per, months)
    if isinstance(rule, Shared):
        return _shared(rule, factor, units)
    listed = {one.unit_id: one.amount for one in rule.amounts} if isinstance(rule, Listed) else {}

    def of_one(unit: UnitFacts) -> Charge | None:
        match rule:
            case Fixed():
                return _stated(rule.amount, factor)
            case ByArea():
                return _by_area(rule, factor, unit)
            case ByQuantity():
                return _by_quantity(rule, factor, unit, readings)
            case Percentage():
                return _percentage(rule, factor, unit, base)
            case _:
                return _stated(listed[unit.id], factor) if unit.id in listed else None

    found = {unit.id: of_one(unit) for unit in units}
    return {unit_id: charge for unit_id, charge in found.items() if charge is not None}


def _stated(amount: Decimal, factor: Fraction) -> Charge:
    return _charge(Fraction(amount) * factor, factor, amount=amount)


def _charge(exact: Fraction, factor: Fraction, **inputs: Decimal | str | None) -> Charge:
    """The inputs are kept with the bill, so that it can be explained years later."""
    return Charge(
        to_paisa(exact),
        {"times": _text(factor), **{name: _plain(value) for name, value in inputs.items()}},
    )


def _missing(what: str) -> Charge:
    return Charge(None, {}, what)


def _plain(value: Decimal | str | None) -> str | None:
    return f"{value:f}" if isinstance(value, Decimal) else value


def _text(factor: Fraction) -> str:
    return str(factor)


def _weight(rule: Shared, unit: UnitFacts) -> Fraction:
    if not rule.weights:
        return Fraction(1)
    return sum(
        (
            Fraction(unit.measures.get(one.measure, Decimal(0))) * Fraction(one.factor)
            for one in rule.weights
        ),
        Fraction(0),
    )


def _shared(rule: Shared, factor: Fraction, units: Sequence[UnitFacts]) -> dict[uuid.UUID, Charge]:
    weights = [_weight(rule, unit) for unit in units]
    found = {
        unit.id: _missing("no_measurement")
        for unit, weight in zip(units, weights, strict=True)
        if not weight
    }
    # Without a missing weight, the others would pay too much.
    if found or not units:
        return found
    total, whole = to_paisa(Fraction(rule.total) * factor), sum(weights, Fraction(0))
    return {
        unit.id: Charge(
            part,
            {
                "times": _text(factor),
                "total": f"{rule.total:f}",
                "weight": _text(weight),
                "of_all": _text(whole),
            },
        )
        for unit, weight, part in zip(units, weights, share_out(total, weights), strict=True)
    }


def _by_area(rule: ByArea, factor: Fraction, unit: UnitFacts) -> Charge:
    size = unit.measures.get(rule.measure)
    if size is None:
        return _missing("no_measurement")
    exact = Fraction(rule.rate) * Fraction(size) * factor
    return _charge(exact, factor, rate=rule.rate, size=size.normalize(), measure=rule.measure)


def _by_quantity(
    rule: ByQuantity, factor: Fraction, unit: UnitFacts, readings: Mapping[uuid.UUID, Decimal]
) -> Charge | None:
    # A reading already covers the whole period.
    if rule.counted == "reading":
        if unit.id not in readings:
            return _missing("no_reading")
        quantity, covers = readings[unit.id], Fraction(1)
    else:
        quantity, covers = Decimal(unit.counts.get(rule.counted, 0)), factor
        if not quantity and not rule.fixed:
            return None
    exact = Fraction(rule.fixed) * factor + price(rule.bands, quantity) * covers
    return _charge(exact, factor, fixed=rule.fixed, quantity=quantity, counted=rule.counted)


def price(bands: Sequence[Band], quantity: Decimal) -> Fraction:
    """Each band prices only what falls in it."""
    found, start = Fraction(0), Decimal(0)
    for band in bands:
        end = quantity if band.up_to is None else min(quantity, band.up_to)
        if end > start:
            found += Fraction(end - start) * Fraction(band.rate)
        start = max(start, end)
    return found


def bands_fit(bands: Sequence[Band]) -> bool:
    """Each ends later than the one before it, and only the last has no end."""
    ends = [band.up_to for band in bands]
    if ends[-1] is not None or None in ends[:-1]:
        return False
    limits = [end for end in ends if end is not None]
    return all(first < second for first, second in itertools.pairwise(limits))


def _percentage(
    rule: Percentage, factor: Fraction, unit: UnitFacts, base: Mapping[uuid.UUID, Decimal]
) -> Charge | None:
    if rule.of_head_id is not None:
        # The other charge already covers the whole bill.
        if unit.id not in base:
            return None
        exact = Fraction(base[unit.id]) * Fraction(rule.percent) / 100
        return _charge(exact, Fraction(1), percent=rule.percent, of=base[unit.id])
    if unit.construction_cost is None:
        return _missing("no_construction_cost")
    exact = Fraction(unit.construction_cost) * Fraction(rule.percent) / 100 * factor
    return _charge(exact, factor, percent=rule.percent, of=unit.construction_cost)
