"""What a society brings from its old books, through the API."""

import uuid
from datetime import date
from typing import Any

import pytest
from sqlalchemy import insert, text, update
from sqlalchemy.exc import DBAPIError

from app.modules.billing.infrastructure.tables import OpenItem, OpenItemComponent
from devtools.example_year import add_register
from tests.books import Bookkeeping, keep_books
from tests.conftest import FakeAccess, context_for
from tests.town import WHY, Resident, Town, ok, refused

DUE = {
    "flat": "a-101",
    "due_on": "2025-12-10",
    "reference": "DEC/1",
    "fund": "general",
    "principal": "900.00",
    "interest": "100.00",
}
ADVANCE = {"flat": "A-102", "fund": "General", "amount": "50.00"}


@pytest.fixture
def books(town: Town) -> Bookkeeping:
    found = keep_books(town, months=1)
    with town.app_db.society_transaction(context_for(found.society), FakeAccess()) as uow:
        add_register(uow, town.clock)
    return found


def body(books: Bookkeeping, **more: Any) -> dict[str, Any]:
    lines = [("1020", 2000), ("1110", 1000), ("2010", -50), ("3900", -2950)]
    return {
        "version": 0,
        "lines": [books.line(*line) for line in lines],
        "dues": [DUE],
        "advances": [ADVANCE],
        **more,
    }


def save(books: Bookkeeping, **more: Any) -> Any:
    sent = books.accountant.inside(books.society, "PUT", "/opening-balance", body(books, **more))
    return ok(sent).json()["opening"]


def step(books: Bookkeeping, what: str, by: str = "accountant") -> Any:
    who = getattr(books, by)
    sent = WHY if what == "reject" else None
    return who.inside(books.society, "POST", f"/opening-balance/{what}", sent)


def problems(books: Bookkeeping, **more: Any) -> set[tuple[str, str]]:
    return {(one["field"], one["code"]) for one in save(books, **more)["problems"]}


def test_old_dues_become_open_items_with_their_own_dates(books: Bookkeeping) -> None:
    assert books.read("/opening-balance") == {"opening": None, "brought": []}
    draft = save(books)
    assert (draft["problems"], draft["on"], draft["difference"]) == ([], "2026-04-01", "0.00")
    ok(step(books, "submit"))
    refused(step(books, "post"), 403, "access.denied")
    posted = ok(step(books, "post", "treasurer")).json()["opening"]
    entry = books.read(f"/journal-entries/{posted['entry_id']}")
    assert (entry["entry_type"], entry["entry_date"], entry["total"], entry["reversible"]) == (
        "opening", "2026-04-01", "3000.00", False,
    )  # fmt: skip
    found = books.read("/receivable-accounts")
    assert [
        (one["flat"], one["party_name"], one["owed"], one["advance"]) for one in found["items"]
    ] == [
        ("A-101", "Farah Khan", "1000.00", "0.00"),
        ("A-102", "Gopal Iyer", "0.00", "50.00"),
    ]
    account = books.read(f"/receivable-accounts/{found['items'][0]['id']}")
    (item,) = account["open_items"]
    assert (item["due_on"], item["original_due_on"], item["reference"]) == (
        "2025-12-10", "2025-12-10", "DEC/1",
    )  # fmt: skip
    assert {one["kind"]: one["amount"] for one in item["components"]} == {
        "principal": "900.00",
        "interest": "100.00",
    }
    assert books.balance("1110") == 1000
    assert books.balance("2010") == -50
    assert books.failing_checks() == []
    refused(step(books, "submit"), 409, "billing.opening_not_open")
    again = books.accountant.inside(
        books.society, "PUT", "/opening-balance", body(books, version=1)
    )
    refused(again, 409, "billing.opening_not_open")


def bring_list(
    admin: Resident, books: Bookkeeping, *rows: dict[str, Any], key: str = "list-0001"
) -> Any:
    return admin.client.post(
        f"/api/v1/societies/{books.society}/register-imports",
        json={
            "dry_run": False,
            "area_kind": "carpet",
            "rows": [{"part": "owner", "name": "Ila Shah", **row} for row in rows],
        },
        headers={"Authorization": f"Bearer {admin.token}", "Idempotency-Key": key},
    )


def test_old_dues_from_the_list_wait_for_the_accountant(town: Town, books: Bookkeeping) -> None:
    admin = town.person("9000000017", books.society, "society_admin")
    owing = {"arrears": "12500.50", "arrears_interest": "300", "arrears_since": "2025-10-10"}
    ok(bring_list(
        admin, books, {"flat": "Z-10", **owing}, {"flat": "Z-2", "advance": "75"}, {"flat": "Z-3"}
    ))  # fmt: skip
    state = books.read("/opening-balance")
    # Only a note. Nothing is in the draft, and nothing in the books.
    assert state["opening"] is None
    assert state["brought"] == [
        {
            "flat": "Z-2", "principal": "0.00", "interest": "0.00", "advance": "75.00",
            "since": None,
        },
        {
            "flat": "Z-10", "principal": "12500.50", "interest": "300.00", "advance": "0.00",
            "since": "2025-10-10",
        },
    ]  # fmt: skip
    assert books.balance("1110") == 0
    save(books)
    ok(step(books, "submit"))
    # Handed in, so nobody would add to it.
    late = bring_list(admin, books, {"flat": "Z-4", "arrears": "5"}, key="list-0002")
    assert [(one["field"], one["code"]) for one in late.json()["errors"]] == [
        ("body.rows.0.arrears", "opening_closed")
    ]
    ok(step(books, "post", "treasurer"))
    assert books.read("/opening-balance")["brought"] == []
    # A list without amounts is still welcome.
    ok(bring_list(admin, books, {"flat": "Z-4", "arrears": "0"}, key="list-0003"))


def test_the_flats_must_add_up_to_the_books(books: Bookkeeping) -> None:
    draft = save(books, dues=[{**DUE, "principal": "800.00"}])
    assert ("body.dues", "dues_differ") in {(p["field"], p["code"]) for p in draft["problems"]}
    dues, advances = draft["agreements"]
    assert (dues["in_books"], dues["by_flat"], dues["difference"]) == (
        "1000.00", "900.00", "100.00",
    )  # fmt: skip
    assert advances["difference"] == "0.00"
    assert step(books, "submit").status_code == 422
    # The same total, but in another fund.
    save_again = {"version": draft["version"], "dues": [{**DUE, "fund": "Sinking fund"}]}
    assert ("body.dues", "dues_differ") in problems(books, **save_again)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"dues": [{**DUE, "flat": "Z-9"}]}, ("body.dues.0.flat", "unknown_flat")),
        ({"dues": [{**DUE, "fund": "Pool"}]}, ("body.dues.0.fund", "unknown_fund")),
        ({"dues": [{**DUE, "due_on": "2062-12-10"}]}, ("body.dues.0.due_on", "after_end")),
        ({"dues": [{**DUE, "principal": "0", "interest": "0"}]},
         ("body.dues.0.principal", "amount_needed")),
        ({"interest_known": False}, ("body.dues.0.interest", "interest_not_known")),
        ({"lines": []}, ("body.lines", "two_lines")),
    ],
)  # fmt: skip
def test_what_cannot_be_right(
    books: Bookkeeping, change: dict[str, Any], problem: tuple[str, str]
) -> None:
    assert problem in problems(books, **change)


@pytest.mark.parametrize(
    ("line", "code"),
    [
        (("1910", 5), "added_by_program"),
        (("1120", 5), "not_offered"),
        (("4010", -5), "year_starts_empty"),
        (("2020", -5), "needs_party"),
    ],
)
def test_accounts_that_do_not_belong_in_an_opening(
    books: Bookkeeping, line: tuple[str, int], code: str
) -> None:
    found = problems(books, lines=[books.line(*line), books.line("1020", 5)])
    assert code in {one for _, one in found}


def test_a_draft_names_the_company_that_a_line_is_about(books: Bookkeeping) -> None:
    guards = books.read("/parties?q=Eagle")["items"][0]
    lines = [
        books.line("1020", 100),
        books.line("2020", -90, of=("party", guards["id"])),
        books.line("2020", -10, of=("party", uuid.uuid4())),
    ]
    draft = save(books, lines=lines, dues=[], advances=[])
    assert [line["party_name"] for line in draft["lines"]] == [None, "Eagle Eye Guards", None]


def test_income_so_far_can_come_along_in_the_middle_of_a_year(town: Town) -> None:
    books = keep_books(town, since="2026-10-01", months=1)
    lines = [books.line("1020", 700), books.line("4010", -700)]
    assert problems(books, lines=lines, dues=[], advances=[]) == set()
    ok(step(books, "submit"))
    ok(step(books, "post", "treasurer"))
    income = books.read("/reports/income-expenditure?since=2026-04-01&until=2026-10-31")
    assert income["total_income"]["amount"] == "700.00"


def test_it_goes_back_with_a_reason_and_can_be_taken_back(books: Bookkeeping) -> None:
    save(books)
    ok(step(books, "submit"))
    refused(step(books, "submit"), 409, "billing.opening_not_open")
    ok(step(books, "withdraw"))
    ok(step(books, "submit"))
    back = ok(step(books, "reject", "treasurer")).json()["opening"]
    assert (back["status"], back["decision_reason"]) == ("draft", WHY["reason"])


def test_the_secretary_sees_dues_but_not_the_books(town: Town, books: Bookkeeping) -> None:
    secretary = town.person("9000000007", books.society, "secretary")
    ok(secretary.inside(books.society, "GET", "/receivable-accounts"))
    refused(secretary.inside(books.society, "GET", "/opening-balance"), 403, "access.denied")


def test_sql_cannot_change_what_was_owed(town: Town, books: Bookkeeping) -> None:
    save(books)
    ok(step(books, "submit"))
    ok(step(books, "post", "treasurer"))
    account = books.read("/receivable-accounts")["items"][0]
    item = books.read(f"/receivable-accounts/{account['id']}")["open_items"][0]
    more = {
        "id": uuid.uuid7(), "society_id": books.society, "item_id": item["id"],
        "kind": "interest", "fund_id": books.fund("General"), "amount": 5,
        "bears_interest": True,
    }  # fmt: skip
    for statement, message in (
        (update(OpenItem).values(due_on=date(2026, 1, 1)), "permission denied"),
        (update(OpenItemComponent).values(amount=1), "permission denied"),
        (text("DELETE FROM billing.open_item_component"), "permission denied"),
        (insert(OpenItemComponent).values(more), "is sealed"),
    ):
        with pytest.raises(DBAPIError, match=message):
            with town.app_db.society_transaction(context_for(books.society), FakeAccess()) as uow:
                uow.session.execute(statement)
