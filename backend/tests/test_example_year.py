"""A whole invented year, compared with statements that were added up by hand.

Every figure below was worked out on paper from `devtools/example_year.py`, not copied from the
program. A chartered accountant still has to confirm them.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from typing import Any

import pytest

from app.core.context import Actor, SocietyContext
from app.core.database import SocietyUnitOfWork
from app.modules.accounting.domain.ledger import EntryType
from devtools.example_year import OPENING, ExampleBooks, written
from tests.books import Bookkeeping, staff_of
from tests.conftest import FakeAccess
from tests.town import Town

YEAR = "since=2026-04-01&until=2027-03-31"


@pytest.fixture
def example(town: Town) -> tuple[ExampleBooks, Bookkeeping]:
    # Bills and payments are written down after they happened.
    town.clock.current = datetime(2027, 4, 1, 10, 0, tzinfo=UTC)
    books = staff_of(town, town.society())
    people = {"accountant": books.accountant, "treasurer": books.treasurer}

    @contextmanager
    def as_(role: str) -> Iterator[SocietyUnitOfWork]:
        actor = Actor(people[role].user_id, uuid.UUID(people[role].session_id))
        context = SocietyContext(books.society, actor, "test-request")
        with town.app_db.society_transaction(context, FakeAccess()) as uow:
            yield uow

    keeper = ExampleBooks(as_, town.clock, town.access.vault)
    keeper.start()
    keeper.bring_old_balances()
    books.learn()
    return keeper, books


def amounts(sections: list[dict[str, Any]]) -> dict[str, str]:
    return {row["code"]: row["amount"] for section in sections for row in section["rows"]}


def test_the_example_itself_balances() -> None:
    for sides in [OPENING, *(one.sides for one in written())]:
        assert sum(round(float(side[2]) * 100) for side in sides) == 0
    assert len(written()) == 15 + 5 * 12 + 4 + 3


def test_a_voucher_between_funds_keeps_the_total_that_was_entered(
    example: tuple[ExampleBooks, Bookkeeping],
) -> None:
    keeper, books = example
    keeper.open_month_of(date(2026, 9, 1))
    entry = keeper.enter(next(one for one in written() if one.narration.startswith("New fixed")))
    between = keeper.enter(next(one for one in written() if "set aside" in one.narration))
    listed = {one["id"]: one["total"] for one in books.read("/journal-entries")["items"]}
    assert (listed[str(entry)], listed[str(between)]) == ("150000.00", "20000.00")
    shown = books.read(f"/journal-entries/{between}")
    assert (shown["total"], len(shown["lines"])) == ("20000.00", 4)


def test_the_opening_position(example: tuple[ExampleBooks, Bookkeeping]) -> None:
    _, books = example
    sheet = books.read("/reports/balance-sheet?as_of=2026-04-01")
    assert sheet["total_assets"]["amount"] == "1171500.00"
    assert sheet["total_liabilities_and_funds"]["amount"] == "1171500.00"
    assert amounts(sheet["liabilities"]) == {"2010": "3000.00", "2020": "18000.00"}
    dues = books.read(f"/accounts/{books.account('1110')}/sub-ledgers?as_of=2026-04-01")
    assert [(one["name"], one["balance"]) for one in dues["items"]] == [
        ("A-101, Farah Khan", "5200.00"),
        ("A-201, Harpreet Singh", "17150.00"),
        ("B-102, Kavita Joshi", "14150.00"),
    ]
    assert dues["total"] == "36500.00"
    assert books.failing_checks() == []


def test_the_statements_of_the_year(example: tuple[ExampleBooks, Bookkeeping]) -> None:
    keeper, books = example
    keeper.write(date(2027, 3, 31))
    keeper.finish_year()

    income = books.read(f"/reports/income-expenditure?{YEAR}")
    assert income["year_closed"] is True
    assert amounts(income["income"]) == {
        "4010": "624000.00",
        "4020": "84000.00",
        "4030": "60000.00",
        "4120": "4320.25",
    }
    assert amounts(income["expenses"]) == {
        "5010": "360000.00",
        "5020": "96000.00",
        "5030": "171006.00",
        "5040": "60000.00",
        "5060": "1250.00",
        "5070": "36000.00",
        "5120": "15000.00",
        "5130": "6450.75",
        "5230": "4000.00",
    }
    assert {row["previous"] for part in income["income"] for row in part["rows"]} == {"0.00"}
    assert income["total_income"]["amount"] == "772320.25"
    assert income["total_expenses"]["amount"] == "749706.75"
    assert income["surplus"]["amount"] == "22613.50"

    sheet = books.read("/reports/balance-sheet?as_of=2027-03-31")
    assert amounts(sheet["assets"]) == {
        "1010": "8549.25",
        "1020": "527364.25",
        "1110": "36500.00",
        "1210": "650000.00",
        "1320": "36000.00",
    }
    assert amounts(sheet["liabilities"]) == {
        "2010": "3000.00",
        "2060": "3000.00",
        "2070": "15000.00",
        "2130": "1800.00",
    }
    assert amounts(sheet["funds"]) == {
        "3010": "25000.00",
        "3020": "120000.00",
        "3030": "773500.00",
        "3040": "33000.00",
        "3900": "284113.50",
    }
    assert sheet["surplus_this_year"]["amount"] == "0.00"
    assert sheet["total_assets"]["amount"] == "1258413.50"
    assert sheet["total_liabilities_and_funds"]["amount"] == "1258413.50"

    money = books.read(f"/reports/receipts-payments?{YEAR}")
    assert (money["opening"], money["closing"]) == ("595000.00", "535913.50")
    assert (money["total_receipts"], money["total_payments"]) == ("912820.25", "971906.75")
    assert amounts(money["receipts"]) == {
        "2060": "3000.00",
        "3030": "89500.00",
        "3040": "48000.00",
        "4010": "624000.00",
        "4020": "84000.00",
        "4030": "60000.00",
        "4120": "4320.25",
    }
    assert amounts(money["payments"])["5060"] == "1250.00"

    funds = books.read(f"/reports/funds?{YEAR}")
    columns = (
        "opening", "added", "used", "closing",
        "owed_by_members", "in_bank", "invested", "owed_by_other_funds", "elsewhere",
    )  # fmt: skip
    assert {row["name"]: [row[name] for name in columns] for row in funds["rows"]} == {
        "General": [
            "281500.00", "772320.25", "769706.75", "284113.50",
            "32500.00", "258413.50", "0.00", "5000.00", "-11800.00",
        ],
        "Reserve fund": [
            "100000.00", "20000.00", "0.00", "120000.00",
            "0.00", "100000.00", "0.00", "20000.00", "0.00",
        ],
        "Sinking fund": [
            "684000.00", "89500.00", "0.00", "773500.00",
            "4000.00", "119500.00", "650000.00", "0.00", "0.00",
        ],
        "Repair and maintenance fund": [
            "60000.00", "48000.00", "75000.00", "33000.00",
            "0.00", "58000.00", "0.00", "-25000.00", "0.00",
        ],
        "Major repair fund": ["0.00"] * 9,
    }  # fmt: skip
    # The report and the ledger come to the same balance for every fund.
    for name, code in (("Sinking fund", "3030"), ("Repair and maintenance fund", "3040")):
        row = next(row for row in funds["rows"] if row["name"] == name)
        ledger = books.read(f"/accounts/{books.account(code)}/ledger?{YEAR}")
        assert ledger["closing"] == f"-{row['closing']}"
    register = books.read("/deposits")["items"]
    assert [one["in_books"] for one in register] == ["500000.00", "150000.00"]
    assert books.failing_checks() == []


def test_the_audit_adjustments_can_be_left_out(
    example: tuple[ExampleBooks, Bookkeeping],
) -> None:
    keeper, books = example
    keeper.write(date(2027, 3, 31))
    keeper.finish_year()
    path = "/reports/trial-balance?as_of=2027-03-31"
    before, after = (books.read(f"{path}&adjustments={flag}") for flag in ("false", "true"))
    assert "5230" not in {row["code"] for row in before["rows"]}
    assert before["debit"] == before["credit"]
    assert after["debit"] == after["credit"]
    assert {one.entry_type for one in written()} >= {EntryType.AUDIT_ADJUSTMENT}
