"""Reading what banks export, and telling which movement is which. No database. The files are
invented, in the shapes that Indian banks are known to use."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.modules.payments.domain.matching import (
    BankLine,
    BookItem,
    candidates,
    exact_pairs,
    mentions,
)
from app.modules.payments.domain.statement_files import (
    FileRead,
    Layout,
    fingerprints,
    read_day,
    read_file,
    read_money,
)

TWO_COLUMNS = [
    ["Example Bank Ltd", "", "", "", "", "", ""],
    ["Account No : XXXXXXXX0001", "", "", "", "Statement of account", "", ""],
    ["Date", "Narration", "Chq./Ref.No.", "Value Dt", "Withdrawal Amt.", "Deposit Amt.",
     "Closing Balance"],
    ["********", "****", "", "", "", "", ""],
    ["01/04/26", "UPI-ASHA EXAMPLE-000000000123", "0000000000000123", "01/04/26", "", "3,500.00",
     "1,03,500.00"],
    ["03/04/26", "CHQ PAID-MICR CTS-LIFT CO", "0000000000000456", "03/04/26", "14,160.00", "",
     "89,340.00"],
    ["", "", "", "", "", "", ""],
    ["STATEMENT SUMMARY :-", "", "", "", "", "", ""],
    ["1,00,000.00", "", "", "", "14,160.00", "3,500.00", "89,340.00"],
]  # fmt: skip
LATEST_FIRST = [
    ["Txn Date", "Description", "Amount", "Dr / Cr", "Balance"],
    ["05-Apr-2026", "Charges", "118.00", "DR", "2,882.00 Cr"],
    ["05-Apr-2026", "Interest", "1,000.00", "CR", "3,000.00 Cr"],
    ["02-Apr-2026", "NEFT in", "2,500.00", "CR", "2,000.00 Cr"],
    ["01-Apr-2026", "Opening Balance", "", "", "500.00 Dr"],
]


def amounts(read: FileRead) -> list[Decimal]:
    return [one.amount for one in read.lines]


def text(*values: Decimal | None) -> list[str]:
    return [str(one) for one in values]


def codes(read: FileRead) -> list[str]:
    return [one.code for one in read.problems]


def test_a_file_with_two_money_columns_is_understood_without_help() -> None:
    read = read_file(TWO_COLUMNS)
    assert (codes(read), amounts(read)) == ([], [Decimal(3500), Decimal(-14160)])
    assert (read.opening, read.closing) == (Decimal(100000), Decimal(89340))
    assert read.layout == Layout(
        "Date", "Narration", "Chq./Ref.No.", "Withdrawal Amt.", "Deposit Amt.",
        balance="Closing Balance",
    )  # fmt: skip
    assert read.lines[1].reference == "0000000000000456"
    # Stars and totals are said to be left out, not hidden.
    assert read.skipped == 3


def test_the_latest_first_and_one_column_for_money_works_too() -> None:
    read = read_file(LATEST_FIRST)
    assert (codes(read), text(*amounts(read))) == ([], ["2500.00", "1000.00", "-118.00"])
    assert [one.on.day for one in read.lines] == [2, 5, 5]
    # Overdrawn at first.
    assert text(read.opening, read.closing) == ["-500.00", "2882.00"]


@pytest.mark.parametrize(
    ("row", "column", "text", "problem"),
    [
        (5, 4, "14,100.00", "balance_breaks"),
        (4, 6, "1,03,500.x0", "not_an_amount"),
        (5, 4, "", "balance_breaks"),
    ],
)
def test_a_file_that_does_not_add_up_is_refused(
    row: int, column: int, text: str, problem: str
) -> None:
    grid = [list(cells) for cells in TWO_COLUMNS]
    grid[row][column] = text
    assert codes(read_file(grid)) == [problem]


def test_a_missing_row_is_noticed() -> None:
    grid = [*TWO_COLUMNS[:5], ["02/04/26", "Cash", "", "", "", "100.00", "1,03,600.00"]]
    assert codes(read_file(grid)) == []
    assert codes(read_file([*grid, TWO_COLUMNS[5]])) == ["balance_breaks"]


def test_without_balances_somebody_types_them() -> None:
    grid = [["Date", "Details", "Debit", "Credit"], ["1/4/2026", "In", "", "100"],
            ["2/4/2026", "Out", "30", "-"]]  # fmt: skip
    assert codes(read_file(grid)) == ["balances_needed"]
    wrong = read_file(grid, None, Decimal(10), Decimal(90))
    assert (codes(wrong), wrong.problems[0].detail) == (["does_not_add_up"], "80.00")
    assert codes(read_file(grid, None, Decimal(10), Decimal(80))) == []


def test_unknown_columns_are_named_so_that_somebody_can_say_which_is_which() -> None:
    grid = [["Bank"], ["Wann", "Was", "Raus", "Rein", "Stand"], ["1/4/2026", "x", "", "5", "5"]]
    read = read_file(grid)
    assert (codes(read), read.titles) == (
        ["columns_unknown"],
        ["Wann", "Was", "Raus", "Rein", "Stand"],
    )
    layout = Layout("Wann", "Was", money_out="Raus", money_in="Rein", balance="Stand")
    assert amounts(read_file(grid, layout)) == [5]


@pytest.mark.parametrize(
    ("text", "day"),
    [
        ("3/4/2026", date(2026, 4, 3)),
        ("03-04-26", date(2026, 4, 3)),
        ("03 Apr 2026", date(2026, 4, 3)),
        ("3-April-2026 10:22:01", date(2026, 4, 3)),
        ("2026-04-03", date(2026, 4, 3)),
        ("31/02/2026", None),
        ("Total", None),
        ("1,00,000.00", None),
        ("", None),
    ],
)
def test_days_are_read_with_the_day_first(text: str, day: date | None) -> None:
    assert read_day(text) == day


@pytest.mark.parametrize(
    ("text", "amount"),
    [
        ("₹ 1,23,456.70", ("123456.70", None)),
        ("500.00 Dr", ("500.00", "dr")),
        ("500.00(Cr)", ("500.00", "cr")),
        ("(500.5)", ("-500.50", None)),
        ("-12", ("-12.00", None)),
        (".50", ("0.50", None)),
    ],
)
def test_amounts_are_exact(text: str, amount: tuple[str, str | None]) -> None:
    assert read_money(text) == (Decimal(amount[0]), amount[1])


@pytest.mark.parametrize("text", ["1.234", "12a", "1.2.3", "(5", "Rs"])
def test_what_is_no_amount_is_not_guessed(text: str) -> None:
    if text == "Rs":
        assert read_money(text) is None
    else:
        with pytest.raises(ValueError, match=r".*"):
            read_money(text)


paise = st.integers(-10_000_00, 10_000_00).filter(bool).map(lambda one: Decimal(one) / 100)


@given(st.lists(paise, min_size=1, max_size=20), paise, st.booleans())
def test_whatever_a_bank_prints_comes_back_the_same(
    moves: list[Decimal], opening: Decimal, latest_first: bool
) -> None:
    rows, running = [], opening
    for place, amount in enumerate(moves):
        running += amount
        sides = ["", f"{amount:,.2f}"] if amount > 0 else [f"{-amount:,.2f}", ""]
        rows.append([f"{1 + place:02}/04/2026", f"line {place}", *sides, f"{running:,.2f}"])
    if latest_first:
        rows.reverse()
    read = read_file([["Date", "Particulars", "Debit", "Credit", "Balance"], *rows])
    assert (codes(read), amounts(read)) == ([], moves)
    assert (read.opening, read.closing) == (opening, running)


def test_two_payments_that_look_alike_are_two() -> None:
    grid = [["Date", "Details", "Debit", "Credit"], *[["1/4/2026", "UPI", "", "100"]] * 2]
    lines = read_file(grid, None, Decimal(0), Decimal(200)).lines
    prints = fingerprints("a", lines)
    assert len(set(prints)) == 2
    assert fingerprints("a", lines[:1]) == prints[:1]
    assert not set(fingerprints("b", lines)) & set(prints)


# Which is which


def at_bank(text: str, amount: int = 100, day: int = 10, reference: str | None = None) -> BankLine:
    return BankLine(uuid.uuid7(), date(2026, 4, day), Decimal(amount), text, reference)


def in_books(
    reference: str | None = None, amount: int = 100, day: int = 9, *names: str
) -> BookItem:
    return BookItem(uuid.uuid7(), date(2026, 4, day), Decimal(amount), reference, names)


@pytest.mark.parametrize(
    ("text", "own", "reference", "same"),
    [
        ("CHQ PAID", "0000000000000123", "000123", True),
        ("CHQ PAID 123 LIFT CO", None, "000123", True),
        ("UPI/412345678901/ASHA", None, "UTR 412345678901", True),
        ("NEFT CR-EXMPN52026040112345-ASHA", None, "exmpn52026040112345", True),
        # Too short to mean anything, or only a part of another number.
        ("CHQ PAID 12", None, "12", False),
        ("UPI/9123456", None, "123456", False),
        ("RENT APRIL", None, "APRIL", False),
        ("ANYTHING", None, None, False),
    ],
)
def test_a_number_is_found_where_banks_put_it(
    text: str, own: str | None, reference: str | None, same: bool
) -> None:
    assert mentions(at_bank(text, reference=own), reference) is same


def test_only_the_same_number_and_amount_is_certain() -> None:
    line, item = at_bank("UPI/412345678901"), in_books("412345678901")
    assert exact_pairs([line], [item]) == [(line, item)]
    assert exact_pairs([line], [in_books("412345678901", 101)]) == []
    assert exact_pairs([line], [in_books(None)]) == []
    # Twice in the books, or twice at the bank: somebody has to look.
    assert exact_pairs([line], [item, in_books("412345678901")]) == []
    assert exact_pairs([line, at_bank("UPI/412345678901")], [item]) == []


def test_a_suggestion_is_clear_only_if_nothing_else_fits() -> None:
    line, item = at_bank("NEFT ASHA"), in_books(None, 100, 1, "A-101", "Asha Example")
    (fit,) = candidates([line], [item])[line.id]
    assert (fit.clear, fit.same_name, fit.days) == (True, True, 9)
    other = in_books(None, 100, 10)
    fits = candidates([line], [other, item])[line.id]
    assert [(one.item, one.clear) for one in fits] == [(item, False), (other, False)]
    # The same amount some days apart, and nothing else, is not clear.
    (fit,) = candidates([line], [in_books(None, 100, 1)])[line.id]
    assert not fit.clear
    assert candidates([line], [in_books(None, -100)]) == {}


def test_what_is_paid_every_month_is_told_apart_by_the_day() -> None:
    lines = [at_bank("NEFT DR HOUSEKEEPING", -8000, day) for day in (2, 20)]
    items = [in_books(None, -8000, day) for day in (1, 19)]
    found = candidates(lines, items)
    for line, item in zip(lines, items, strict=True):
        assert [(one.item, one.clear) for one in found[line.id] if one.clear] == [(item, True)]
    # Several members pay the same within days, so for money that came in it says nothing.
    lines = [at_bank("NEFT CR", 8000, day) for day in (2, 20)]
    items = [in_books(None, 8000, day) for day in (1, 19)]
    assert not any(one.clear for fits in candidates(lines, items).values() for one in fits)
