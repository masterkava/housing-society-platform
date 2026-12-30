"""The rules of billing that need no database: prices, sharing, interest, tax and settling."""

import uuid
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.modules.billing.domain.charges import (
    AppliesTo,
    Band,
    Per,
    UnitFacts,
    bands_fit,
    calculate,
    pays,
    price,
    read_rule,
)
from app.modules.billing.domain.interest import (
    Charged,
    Part,
    Rate,
    Terms,
    first_day,
    interest_on,
)
from app.modules.billing.domain.money import share_out, to_paisa, to_rupee
from app.modules.billing.domain.settling import Order, Unpaid, settle
from app.modules.billing.domain.tax import GstMethod, MonthSoFar, assess, tax_on

AMOUNT = st.decimals(min_value=Decimal("0.01"), max_value=100_000, places=2)
START = date(2027, 4, 11)
TWELVE = Terms([Rate(date(2020, 1, 1), Decimal(12))])


def total(amounts: Any) -> Decimal:
    return sum(amounts, Decimal(0))


# Rounding


@given(AMOUNT, st.lists(st.integers(1, 1000), min_size=1, max_size=40))
def test_shares_add_up_and_are_fair(amount: Decimal, weights: list[int]) -> None:
    parts = share_out(amount, [Fraction(one) for one in weights])
    assert total(parts) == amount
    for part, weight in zip(parts, weights, strict=True):
        exact = Fraction(amount) * weight / sum(weights)
        assert abs(Fraction(part) - exact) < Fraction(1, 100)


def test_the_first_flats_get_the_paise_that_are_left() -> None:
    assert share_out(Decimal(100), [Fraction(1)] * 3) == [
        Decimal(one) for one in ("33.34", "33.33", "33.33")
    ]


def test_half_a_paisa_goes_up() -> None:
    assert to_paisa(Fraction(1, 200)) == Decimal("0.01")
    assert to_rupee(Decimal("10.50")) == 11
    assert to_rupee(Decimal("10.49")) == 10


# Charges


def flat(label: str, **more: Any) -> UnitFacts:
    return UnitFacts(uuid.uuid5(uuid.NAMESPACE_OID, label), label, label, "flat", **more)


A = flat(
    "A",
    nodes=frozenset({uuid.uuid5(uuid.NAMESPACE_OID, "wing")}),
    has_lift=True,
    occupancy="let",
    construction_cost=Decimal(1_200_000),
    measures={"carpet": Decimal(600), "water_inlets_15_mm": Decimal(3)},
    counts={"cars": 2},
)
B = flat("B", measures={"carpet": Decimal(400), "water_inlets_15_mm": Decimal(5)})


def cost(rule: dict[str, Any], per: Per = Per.MONTH, months: int = 1, **more: Any) -> list[Any]:
    found = calculate(read_rule(rule), per, months, [A, B], **{"readings": {}, "base": {}, **more})
    return [
        (found[one.id].problem or str(found[one.id].amount)) if one.id in found else None
        for one in (A, B)
    ]


@pytest.mark.parametrize(
    ("rule", "per", "months", "expected"),
    [
        ({"method": "fixed", "amount": "3000"}, Per.MONTH, 3, ["9000.00", "9000.00"]),
        ({"method": "fixed", "amount": "3000"}, Per.BILL, 3, ["3000.00", "3000.00"]),
        ({"method": "shared", "total": "1001"}, Per.MONTH, 1, ["500.50", "500.50"]),
        (
            {"method": "shared", "total": "800", "weights": [{"measure": "water_inlets_15_mm"}]},
            Per.MONTH, 1, ["300.00", "500.00"],
        ),
        ({"method": "area", "rate": "3.5", "measure": "carpet"}, Per.MONTH, 1,
         ["2100.00", "1400.00"]),
        ({"method": "area", "rate": "3.5", "measure": "built_up"}, Per.MONTH, 1,
         ["no_measurement", "no_measurement"]),
        # 0.25% of 12 lakh is 3,000 a year.
        ({"method": "percentage", "percent": "0.25"}, Per.YEAR, 1,
         ["250.00", "no_construction_cost"]),
        ({"method": "quantity", "counted": "cars",
          "bands": [{"up_to": "1", "rate": "200"}, {"rate": "500"}]}, Per.MONTH, 1,
         ["700.00", None]),
        ({"method": "listed", "amounts": [{"unit_id": str(B.id), "amount": "75"}]}, Per.BILL, 1,
         [None, "75.00"]),
    ],
)  # fmt: skip
def test_what_each_method_comes_to(
    rule: dict[str, Any], per: Per, months: int, expected: list[Any]
) -> None:
    assert cost(rule, per, months) == expected


def test_a_percentage_of_another_charge() -> None:
    rule = {"method": "percentage", "percent": "10", "of_head_id": str(uuid.uuid7())}
    assert cost(rule, base={A.id: Decimal("3333.35")}) == ["333.34", None]


def test_a_reading_covers_the_whole_bill() -> None:
    rule = {"method": "quantity", "fixed": "50", "counted": "reading", "bands": [{"rate": "2"}]}
    # The fixed part is for each month.
    assert cost(rule, months=3, readings={A.id: Decimal(10)}) == ["170.00", "no_reading"]


def test_who_pays() -> None:
    assert pays(AppliesTo(), B)
    for rule, a, b in (
        (AppliesTo(node_ids=list(A.nodes)), True, False),
        (AppliesTo(occupancy="let"), True, False),
        (AppliesTo(occupancy="vacant"), False, True),
        (AppliesTo(only_with_lift=True), True, False),
        (AppliesTo(unit_kinds=["shop"]), False, False),
    ):
        assert (pays(rule, A), pays(rule, B)) == (a, b), rule


@given(st.integers(0, 60))
def test_each_band_prices_what_falls_in_it(quantity: int) -> None:
    bands = [
        Band(up_to=Decimal(20), rate=Decimal(0)),
        Band(up_to=Decimal(30), rate=Decimal(5)),
        Band(rate=Decimal(9)),
    ]
    assert bands_fit(bands)
    by_hand = sum(0 if n <= 20 else 5 if n <= 30 else 9 for n in range(1, quantity + 1))
    assert price(bands, Decimal(quantity)) == by_hand
    assert not bands_fit(bands[:2])
    assert not bands_fit([bands[1], bands[0], bands[2]])


# Interest


def test_the_example_of_the_financial_architecture() -> None:
    """4,500 overdue by 31 days at 12% a year (section 7.3)."""
    part = Part(uuid.uuid7(), Decimal(4500))
    (found,) = interest_on([part], date(2027, 5, 11), date(2027, 6, 11), TWELVE)
    assert found.amount == Decimal("45.86")


def test_grace_moves_the_first_day() -> None:
    assert first_day(date(2027, 4, 10), 0, date(2020, 1, 1)) == START
    assert first_day(date(2027, 4, 10), 5, date(2020, 1, 1)) == date(2027, 4, 16)
    assert first_day(date(2025, 4, 10), 0, START) == START


def test_a_leap_year_costs_no_more_than_the_yearly_rate() -> None:
    part = Part(uuid.uuid7(), Decimal(1000))
    for year in (2027, 2028):
        found = interest_on([part], date(year, 1, 1), date(year + 1, 1, 1), TWELVE)
        assert total(one.amount for one in found) == 120


def test_a_new_rate_counts_from_its_day() -> None:
    rates = [Rate(date(2020, 1, 1), Decimal(12)), Rate(date(2027, 5, 1), Decimal(6))]
    part = Part(uuid.uuid7(), Decimal(36500))
    found = interest_on([part], date(2027, 4, 21), date(2027, 5, 11), Terms(rates))
    assert [one.amount for one in found] == [120, 60]


PAID = st.lists(st.tuples(st.integers(0, 120), st.integers(1, 100_00)), max_size=4)


@given(st.lists(st.tuples(st.integers(100, 10_000_00), PAID), min_size=1, max_size=5),
       st.integers(1, 120), st.integers(1, 119))  # fmt: skip
def test_no_day_is_missed_or_counted_twice(
    dues: list[tuple[int, list[tuple[int, int]]]], days: int, cut: int
) -> None:
    parts = [
        Part(
            uuid.uuid7(),
            Decimal(owed) / 100,
            [(START + timedelta(days=on), Decimal(paid) / 100) for on, paid in settled],
        )
        for owed, settled in dues
    ]
    end = START + timedelta(days=days)
    whole = interest_on(parts, START, end, TWELVE)
    for part in parts:
        rows = [one for one in whole if one.component_id == part.id]
        for n in range(days):
            day = START + timedelta(days=n)
            covering = [one for one in rows if one.start <= day < one.end]
            owed = part.unpaid_on(day)
            assert [one.principal for one in covering] == ([owed] if owed > 0 else [])
    # Two bills charge what one would have, apart from the rounding of each stretch.
    middle = min(START + timedelta(days=cut), end)
    twice = interest_on(parts, START, middle, TWELVE) + interest_on(parts, middle, end, TWELVE)
    assert abs(amount(twice) - amount(whole)) <= Decimal("0.02")
    # With a cut where the first bill ended, both ways are exactly the same.
    assert interest_on(parts, START, end, Terms(TWELVE.rates, [middle])) == twice


def amount(found: list[Charged]) -> Decimal:
    return total(one.amount for one in found)


# GST


@pytest.mark.parametrize(
    ("charged", "before", "method", "taxed", "late"),
    [
        ("7500", ("0", "0"), GstMethod.WHOLE, "0", "0"),
        ("7500.01", ("0", "0"), GstMethod.WHOLE, "7500.01", "0"),
        ("8000", ("0", "0"), GstMethod.EXCESS, "500", "0"),
        ("1000", ("7000", "0"), GstMethod.WHOLE, "1000", "7000"),
        ("1000", ("7000", "0"), GstMethod.EXCESS, "500", "0"),
        ("1000", ("8000", "8000"), GstMethod.WHOLE, "1000", "0"),
        ("1000", ("8000", "500"), GstMethod.EXCESS, "1000", "0"),
    ],
)
def test_the_limit_for_each_flat_and_month(
    charged: str, before: tuple[str, str], method: GstMethod, taxed: str, late: str
) -> None:
    month = MonthSoFar(*(Decimal(one) for one in before))
    found = assess(Decimal(charged), [month], method)
    assert (found.taxable, found.taxable_late) == (Decimal(taxed), Decimal(late))


def test_a_bill_for_three_months_is_tested_by_the_month() -> None:
    months = [MonthSoFar()] * 3
    assert assess(Decimal(22_500), months, GstMethod.WHOLE).taxable == 0
    assert assess(Decimal(24_000), months, GstMethod.EXCESS).taxable == 1500


def test_both_halves_of_the_tax_are_equal() -> None:
    tax = tax_on(Decimal("8000.05"))
    assert (tax.central, tax.state) == (Decimal("720.00"), Decimal("720.00"))


# Settling


@given(
    st.lists(
        st.tuples(st.integers(0, 3), st.sampled_from(["principal", "interest", "tax"]), AMOUNT),
        max_size=12,
    ),
    AMOUNT,
    st.sampled_from(Order),
)
def test_a_payment_settles_no_more_than_is_owed_and_the_oldest_first(
    dues: list[tuple[int, str, Decimal]], paid: Decimal, order: Order
) -> None:
    items = [uuid.UUID(int=n) for n in range(4)]
    unpaid = [
        Unpaid(uuid.uuid7(), items[n], START + timedelta(days=n), kind, uuid.uuid7(), owed)
        for n, kind, owed in dues
    ]
    settled, left = settle(paid, unpaid, order)
    by_component = {one.component_id: one.amount for one in settled}
    assert total(by_component.values()) + left == paid
    for one in unpaid:
        assert 0 <= by_component.get(one.component_id, 0) <= one.amount
    # Nothing newer is touched while something older is open.
    for one in unpaid:
        if by_component.get(one.component_id, 0) < one.amount:
            assert left == 0
            assert not any(
                newer.component_id in by_component for newer in unpaid if newer.due_on > one.due_on
            )


def test_principal_or_interest_comes_first_as_the_society_chose() -> None:
    item, fund = uuid.uuid7(), uuid.uuid7()
    dues = [
        Unpaid(uuid.uuid7(), item, START, kind, fund, Decimal(owed))
        for kind, owed in (("principal", 300), ("principal", 100), ("tax", 72), ("interest", 50))
    ]

    def paid(order: Order) -> list[Decimal]:
        settled, _ = settle(Decimal(236), dues, order)
        by_id = {one.component_id: one.amount for one in settled}
        return [by_id.get(one.component_id, Decimal(0)) for one in dues]

    # Tax goes with the principal, each in proportion.
    assert paid(Order.PRINCIPAL_FIRST) == [150, 50, 36, 0]
    assert paid(Order.INTEREST_FIRST) == [
        Decimal("118.22"), Decimal("39.41"), Decimal("28.37"), 50,
    ]  # fmt: skip
