"""The books of a society: vouchers, periods, closing and statements, through the API."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy import Executable, insert, select, text, update
from sqlalchemy.exc import DBAPIError

from app.core.database import Database
from app.modules.access.infrastructure.tables import RoleAssignment
from app.modules.accounting.application.posting import (
    NotBalanced,
    Posting,
    PostingKeyReused,
    post,
)
from app.modules.accounting.domain.ledger import (
    EntryType,
    Line,
    closing_lines,
    settle_between_funds,
    swapped,
    totals,
)
from app.modules.accounting.infrastructure.tables import (
    FinancialYear,
    Investment,
    JournalEntry,
    JournalLine,
    Period,
)
from tests.books import Bookkeeping, keep_books
from tests.conftest import FakeAccess, FakeClock, context_for
from tests.town import ASHA, BIMAL, WHY, Town, ok, refused

SALE = (("1020", 500), ("4130", -500))


def codes(response: Any) -> set[str]:
    assert response.status_code == 422, response.text
    return {one["code"] for one in response.json()["errors"]}


# Rules without a database

INTER_FUND = uuid.uuid7()
AMOUNTS = st.integers(1, 10**9).map(lambda paise: Decimal(paise).scaleb(-2))
FUNDS, ACCOUNTS = ([uuid.uuid7() for _ in range(4)] for _ in range(2))
SIDES = st.lists(
    st.tuples(st.sampled_from(ACCOUNTS), st.sampled_from(FUNDS), AMOUNTS, st.booleans()), min_size=1
)


def balanced(sides: list[tuple[uuid.UUID, uuid.UUID, Decimal, bool]]) -> list[Line]:
    lines = [
        Line(account, fund, debit=amount) if left else Line(account, fund, credit=amount)
        for account, fund, amount, left in sides
    ]
    debit, credit = totals(lines)
    if debit > credit:
        lines.append(Line(ACCOUNTS[0], FUNDS[0], credit=debit - credit))
    elif credit > debit:
        lines.append(Line(ACCOUNTS[0], FUNDS[0], debit=credit - debit))
    return lines


@given(SIDES)
def test_every_entry_balances_within_each_fund(sides: Any) -> None:
    lines = settle_between_funds(balanced(sides), INTER_FUND)
    for fund in FUNDS:
        debit, credit = totals([line for line in lines if line.fund_id == fund])
        assert debit == credit
    owed = totals([line for line in lines if line.account_id == INTER_FUND])
    assert owed[0] == owed[1]
    # Taking it back leaves nothing, and needs no lines of its own.
    back = swapped(lines)
    assert settle_between_funds(back, INTER_FUND) == back


@given(st.dictionaries(st.tuples(st.sampled_from(ACCOUNTS), st.sampled_from(FUNDS)), AMOUNTS))
def test_closing_empties_every_account_and_balances(balances: Any) -> None:
    to = {fund: uuid.uuid7() for fund in FUNDS}
    signed = {key: -v if key[0] == ACCOUNTS[0] else v for key, v in balances.items()}
    lines = closing_lines(signed, to)
    for (account, fund), balance in signed.items():
        (line,) = [one for one in lines if (one.account_id, one.fund_id) == (account, fund)]
        assert balance + line.debit - line.credit == 0
    for fund in FUNDS:
        debit, credit = totals([line for line in lines if line.fund_id == fund])
        assert debit == credit


# Starting


def test_the_books_start_with_a_chart_and_the_months_that_are_left(town: Town) -> None:
    books = keep_books(town, since="2026-10-01", months=1)
    (year,) = books.read("/financial-years")["items"]
    assert (year["label"], year["starts_on"], year["ends_on"]) == (
        "2026-27", "2026-04-01", "2027-03-31",
    )  # fmt: skip
    assert [one["number"] for one in year["periods"]] == [7, 8, 9, 10, 11, 12, 13]
    assert [one["status"] for one in year["periods"]] == ["open", *["future"] * 6]
    general = books.funds["General"]
    assert general["balance_account_id"] == books.account("3900")
    assert books.accounts["3900"]["fund_id"] == general["id"]
    again = books.accountant.inside(
        books.society, "POST", "/books", {"chart": "association", "from_month": "2026-10-01"}
    )
    refused(again, 409, "accounting.books_started")


def test_a_society_without_books_says_so(town: Town) -> None:
    society = town.society()
    accountant = town.person(BIMAL, society, "accountant")
    assert ok(accountant.inside(society, "GET", "/financial-years")).json()["items"] == []
    refused(accountant.inside(society, "GET", "/accounts"), 409, "accounting.books_not_started")


def test_the_society_administrator_sees_no_figures(town: Town) -> None:
    books = keep_books(town)
    asha = town.person(ASHA, books.society, "society_admin")
    for path in ("/accounts", "/vouchers", "/journal-entries", "/reports/balance-sheet"):
        query = "?as_of=2026-04-30" if "reports" in path else ""
        refused(asha.inside(books.society, "GET", path + query), 403, "access.denied")


# Vouchers


def test_one_person_prepares_and_another_posts(town: Town) -> None:
    books = keep_books(town)
    voucher = books.prepare("2026-04-10", *SALE)
    assert books.balance("1020") == 0
    refused(books.approve(voucher, books.accountant), 403, "access.denied")
    posted = ok(books.approve(voucher)).json()
    assert (posted["status"], posted["entry_number"]) == ("posted", "JV/2026-27/00001")
    entry = books.read(f"/journal-entries/{posted['entry_id']}")
    assert entry["total"] == "500.00"
    assert [(one["account_code"], one["debit"], one["credit"]) for one in entry["lines"]] == [
        ("1020", "500.00", "0.00"),
        ("4130", "0.00", "500.00"),
    ]
    assert books.balance("1020") == 500
    refused(books.approve(voucher), 409, "accounting.voucher_not_open")
    assert {"accounting.voucher.submitted", "accounting.entry.posted"} <= set(
        town.audited(books.society)
    )


def test_somebody_with_both_roles_still_needs_a_second_person(town: Town) -> None:
    books = keep_books(town)
    both = books.treasurer
    with town.app_db.society_transaction(context_for(books.society), FakeAccess()) as uow:
        uow.session.add(
            RoleAssignment(
                id=uuid.uuid7(),
                society_id=books.society,
                membership_id=both.membership,
                role="accountant",
                status="active",
                reason="test",
                proposed_at=FakeClock().now(),
            )
        )
    body = books.body("2026-04-10", *SALE)
    voucher = ok(both.inside(books.society, "POST", "/vouchers", body)).json()["id"]
    ok(both.inside(books.society, "POST", f"/vouchers/{voucher}/submit"))
    refused(books.approve(voucher, both), 403, "accounting.second_person_needed")
    # Somebody else who hands it in does not help, because the writer still approves their own.
    ok(both.inside(books.society, "POST", f"/vouchers/{voucher}/withdraw"))
    ok(books.accountant.inside(books.society, "POST", f"/vouchers/{voucher}/submit"))
    refused(books.approve(voucher, both), 403, "accounting.second_person_needed")


def test_posting_needs_a_recent_second_factor(town: Town) -> None:
    books = keep_books(town)
    voucher = books.prepare("2026-04-10", *SALE)
    town.second_factor(books.treasurer.session_id, fresh=False)
    refused(books.approve(voucher), 401, "auth.step_up_needed")


def test_a_draft_may_be_wrong_but_not_handed_in(town: Town) -> None:
    books = keep_books(town)
    send = books.accountant.inside
    body = books.body("2026-04-10", ("1020", 500), ("4130", -400))
    voucher = ok(send(books.society, "POST", "/vouchers", body)).json()
    assert voucher["examined"]["difference"] == "100.00"
    submit = f"/vouchers/{voucher['id']}/submit"
    assert codes(send(books.society, "POST", submit)) == {"not_balanced"}
    path = f"/vouchers/{voucher['id']}"
    fixed = {**books.body("2026-04-10", *SALE), "version": voucher["version"]}
    ok(send(books.society, "PUT", path, fixed))
    refused(send(books.society, "PUT", path, fixed), 409, "resource.changed")
    ok(send(books.society, "POST", submit))
    refused(send(books.society, "PUT", path, fixed), 409, "accounting.voucher_not_open")


def test_a_rejected_voucher_goes_back_with_the_reason(town: Town) -> None:
    books = keep_books(town)
    voucher = books.prepare("2026-04-10", *SALE)
    sent = books.treasurer.inside(books.society, "POST", f"/vouchers/{voucher}/reject", WHY)
    assert ok(sent).json()["status"] == "draft"
    found = books.read(f"/vouchers/{voucher}")
    assert found["decision_reason"] == WHY["reason"]
    assert [one["id"] for one in books.read("/vouchers?status=draft")["items"]] == [voucher]


@pytest.mark.parametrize(
    ("lines", "problem"),
    [
        ([("1000", 5), ("4130", -5)], "unknown_account"),
        ([("2020", 5), ("1020", -5)], "needs_party"),
        ([("2020", 5, "General", ("party", uuid.uuid7())), ("1020", -5)], "needs_party"),
        ([("5010", 5, "General", ("party", uuid.uuid7())), ("1020", -5)], "needs_nothing"),
        ([("1210", 5, "General", ("investment", uuid.uuid7())), ("1020", -5)], "needs_investment"),
        ([("1910", 5), ("1020", -5)], "added_by_program"),
        ([("1110", 5, "General", ("receivable_account", uuid.uuid7())), ("4010", -5)],
         "from_bills_only"),
        ([("3030", 5), ("1020", -5)], "other_fund"),
        ([("5060", 5, "Sinking fund"), ("1020", -5, "Sinking fund")], "fund_is_direct"),
        ([("3900", 5), ("1020", -5)], "fund_through_statement"),
        ([("1020", 5), ("4130", -4)], "not_balanced"),
        ([("1020", 5)], "two_lines"),
    ],
)  # fmt: skip
def test_what_a_voucher_may_not_say(town: Town, lines: Any, problem: str) -> None:
    books = keep_books(town, months=1)
    body = books.body("2026-04-10", *lines)
    found = books.accountant.inside(books.society, "POST", "/voucher-previews", body)
    assert problem in {one["code"] for one in ok(found).json()["problems"]}


def test_paying_for_one_fund_from_another_shows_what_it_owes(town: Town) -> None:
    books = keep_books(town)
    lines = (("3040", 900, "Repair and maintenance fund"), ("1020", -900, "General"))
    preview = books.accountant.inside(
        books.society, "POST", "/voucher-previews", books.body("2026-05-02", *lines)
    )
    assert ok(preview).json()["added_lines"] == 2
    books.enter("2026-05-02", *lines)
    found = books.read("/reports/funds?since=2026-04-01&until=2026-05-31")
    rows = {row["name"]: row for row in found["rows"]}
    repair = rows["Repair and maintenance fund"]
    assert (repair["used"], repair["closing"], repair["owed_by_other_funds"]) == (
        "900.00", "-900.00", "-900.00",
    )  # fmt: skip
    assert rows["General"]["owed_by_other_funds"] == "900.00"
    assert found["total"]["owed_by_other_funds"] == "0.00"


def test_a_fund_may_be_shown_through_the_income_statement_instead(town: Town) -> None:
    """The auditor chooses. The fund statement is the same either way."""
    books = keep_books(town, months=12)
    name = "Repair and maintenance fund"
    fund = books.funds[name]
    keep = ("version", "name", "purpose", "restricted", "active")
    body = {key: fund[key] for key in keep} | {"treatment": "through_statement"}
    ok(books.accountant.inside(books.society, "PUT", f"/funds/{fund['id']}", body))
    books.enter("2026-04-10", ("1020", 1000, name), ("4130", -1000, name))
    books.enter("2026-04-20", ("5060", 300, name), ("1020", -300, name))
    path = "/reports/funds?since=2026-04-01&until=2027-03-31"

    def of_fund() -> tuple[str, ...]:
        row = next(row for row in books.read(path)["rows"] if row["name"] == name)
        return row["added"], row["used"], row["closing"], row["in_bank"]

    before = of_fund()
    assert before == ("1000.00", "300.00", "700.00", "700.00")
    books.close(*range(1, 13))
    books.open_months(13)
    books.close(13)
    assert of_fund() == before
    ledger = f"/accounts/{books.account('3040')}/ledger?since=2026-04-01&until=2027-03-31"
    assert books.read(ledger)["closing"] == "-700.00"


# Reversals


def test_a_mistake_is_taken_back_by_a_second_entry(town: Town) -> None:
    books = keep_books(town)
    entry = books.enter("2026-04-10", ("5060", 500), ("1020", -500))
    path = f"/journal-entries/{entry}/reversal"
    body = {"entry_date": "2026-05-01", "reason": "typed twice"}
    early = books.accountant.inside(
        books.society, "POST", path, {**body, "entry_date": "2026-04-01"}
    )
    assert codes(early) == {"before_start"}
    voucher = ok(books.accountant.inside(books.society, "POST", path, body)).json()
    again = books.accountant.inside(books.society, "POST", path, body)
    refused(again, 409, "accounting.already_reversed")
    ok(books.approve(voucher["id"]))
    first = books.read(f"/journal-entries/{entry}")
    second = books.read(f"/journal-entries/{first['reversed_by']['id']}")
    assert second["reverses"]["id"] == entry
    assert not first["reversible"]
    assert not second["reversible"]
    assert books.balance("1020") == 0
    assert books.balance("5060") == 0
    # April keeps what it said, and the money that came back is not income.
    assert books.balance("5060", "2026-04-30") == 500
    paid = books.read("/reports/receipts-payments?since=2026-04-01&until=2026-05-31")
    assert (paid["total_receipts"], paid["total_payments"]) == ("0.00", "0.00")
    refused(
        books.accountant.inside(
            books.society, "POST", f"/journal-entries/{second['id']}/reversal", body
        ),
        409,
        "accounting.not_reversible",
    )


# Periods


def test_months_open_and_close_in_order(town: Town) -> None:
    books = keep_books(town, months=2)
    refused(books.step(4, "open"), 409, "accounting.earlier_period_open")
    refused(books.step(2, "request-close"), 409, "accounting.earlier_period_open")
    refused(books.step(13, "open"), 409, "accounting.earlier_period_open")
    late = books.accountant.inside(
        books.society, "POST", "/voucher-previews", books.body("2026-06-10", *SALE)
    )
    assert {one["code"] for one in ok(late).json()["problems"]} == {"period_not_open"}
    ok(books.step(1, "request-close"))
    refused(books.step(1, "request-close"), 409, "accounting.already_requested")
    refused(books.decide(books.accountant), 403, "access.denied")
    ok(books.decide(books.treasurer))
    assert [one["status"] for one in books.periods()][:3] == ["closed", "open", "future"]


def test_a_soft_closed_month_takes_only_explained_entries(town: Town) -> None:
    books = keep_books(town)
    waiting = books.prepare("2026-04-10", *SALE)
    ok(books.step(1, "soft-close"))
    assert codes(books.approve(waiting)) == {"reason_needed"}
    ok(books.approve(books.prepare("2026-04-11", *SALE, reason="bill came late")))
    ok(books.step(1, "resume", books.treasurer))
    ok(books.approve(waiting))


def test_reopening_a_month_needs_the_treasurer_and_the_chairman(town: Town) -> None:
    books = keep_books(town)
    books.enter("2026-04-10", *SALE)
    books.close(1)
    refused(books.approve(books_wait(books)), 409, "accounting.voucher_not_open")
    refused(books.step(1, "request-reopen"), 403, "access.denied")
    ok(books.step(1, "request-reopen", books.treasurer))
    refused(books.decide(books.treasurer), 403, "access.denied")
    ok(books.decide(books.chairman))
    assert books.periods()[0]["status"] == "soft_closed"
    books.enter("2026-04-12", *SALE, reason="forgotten")
    books.close(1)
    assert books.failing_checks() == []


def books_wait(books: Bookkeeping) -> str:
    """A draft for the closed month. It cannot be handed in."""
    body = books.body("2026-04-12", *SALE)
    voucher = str(
        ok(books.accountant.inside(books.society, "POST", "/vouchers", body)).json()["id"]
    )
    sent = books.accountant.inside(books.society, "POST", f"/vouchers/{voucher}/submit")
    assert codes(sent) == {"period_not_open"}
    return voucher


def test_a_request_can_be_withdrawn_or_refused(town: Town) -> None:
    books = keep_books(town)
    ok(books.step(1, "request-close"))
    request = books.read("/financial-years")["requests"][0]["id"]
    withdraw = f"/close-requests/{request}/withdraw"
    refused(books.treasurer.inside(books.society, "POST", withdraw), 403, "access.denied")
    ok(books.accountant.inside(books.society, "POST", withdraw))
    ok(books.step(1, "request-close"))
    ok(books.decide(books.treasurer, "reject"))
    assert books.periods()[0]["status"] == "open"


def test_nothing_is_posted_into_a_month_while_it_closes(town: Town) -> None:
    """Either the entry is in the digest, or it is refused."""
    books = keep_books(town)
    vouchers = [books.prepare("2026-04-10", *SALE) for _ in range(6)]
    ok(books.step(1, "request-close"))
    with ThreadPoolExecutor(7) as pool:
        closing = pool.submit(books.decide, books.treasurer)
        answers = list(pool.map(books.approve, vouchers))
    ok(closing.result())
    assert {answer.status_code for answer in answers} <= {200, 409, 422}
    posted = len([answer for answer in answers if answer.status_code == 200])
    assert books.balance("1020") == 500 * posted
    assert books.failing_checks() == []


def test_numbers_have_no_gap_when_many_post_at_once(town: Town) -> None:
    books = keep_books(town)
    vouchers = [books.prepare("2026-04-10", *SALE) for _ in range(8)]
    with ThreadPoolExecutor(8) as pool:
        found = [ok(one).json()["entry_number"] for one in pool.map(books.approve, vouchers)]
    assert sorted(found) == [f"JV/2026-27/{number:05}" for number in range(1, 9)]


# Closing the year


def test_a_year_closes_once_and_the_next_carries_on(town: Town) -> None:
    books = keep_books(town, months=12)
    books.enter("2026-06-10", ("1020", 900), ("4130", -900))
    ok(books.accountant.inside(books.society, "POST", "/financial-years"))
    books.open_months(1)
    books.enter("2027-04-05", ("5130", 100), ("1020", -100))
    # Before the close, the surplus is shown as one of an earlier year.
    sheet = books.read("/reports/balance-sheet?as_of=2027-04-30")
    assert (sheet["surplus_this_year"]["amount"], sheet["surplus_earlier"]["amount"]) == (
        "-100.00", "900.00",
    )  # fmt: skip
    books.close(*range(1, 13), year=1)
    books.open_months(13, year=1)
    adjusted = books.prepare(
        "2027-03-31", ("5120", 250), ("2070", -250), entry_type="audit_adjustment"
    )
    ok(books.approve(adjusted))
    books.close(13, year=1)
    closed = books.read("/financial-years")["items"][1]
    assert closed["status"] == "closed"
    sheet = books.read("/reports/balance-sheet?as_of=2027-04-30")
    assert (sheet["surplus_this_year"]["amount"], sheet["surplus_earlier"]["amount"]) == (
        "-100.00", "0.00",
    )  # fmt: skip
    assert sheet["total_assets"]["amount"] == "800.00"
    assert sheet["total_liabilities_and_funds"]["amount"] == "800.00"
    assert books.balance("3900", "2027-04-30") == -650
    # The statement of the closed year still shows its income, although it was carried away.
    statement = books.read("/reports/income-expenditure?since=2026-04-01&until=2027-03-31")
    assert (statement["year_closed"], statement["surplus"]["amount"]) == (True, "650.00")
    before = books.read("/reports/trial-balance?as_of=2027-03-31&adjustments=false")
    assert {row["code"] for row in before["rows"]} == {"1020", "4130"}
    refused(
        books.step(12, "request-reopen", books.treasurer, year=1), 409, "accounting.period_step"
    )
    assert books.failing_checks() == []


def test_the_months_stay_closed_once_adjustments_began(town: Town) -> None:
    books = keep_books(town, months=12)
    books.close(*range(1, 13))
    ok(books.step(12, "request-reopen", books.treasurer))
    books.open_months(13)
    refused(books.decide(books.chairman), 409, "accounting.period_step")


# What the database refuses, whoever asks


def lines_for(
    books: Bookkeeping, entry: uuid.UUID, *sides: tuple[str, int]
) -> list[dict[str, Any]]:
    return [
        {
            "id": uuid.uuid7(), "society_id": books.society, "entry_id": entry,
            "entry_date": "2026-04-10", "position": position,
            "account_id": books.account(code), "fund_id": books.fund("General"),
            "debit": max(amount, 0), "credit": max(-amount, 0),
        }
        for position, (code, amount) in enumerate(sides, 20)
    ]  # fmt: skip


def entry_for(books: Bookkeeping, **more: Any) -> dict[str, Any]:
    (year,) = books.read("/financial-years")["items"]
    return {
        "id": uuid.uuid7(), "society_id": books.society, "year_id": year["id"],
        "period_id": books.period(1), "serial": 900, "number": "x", "entry_type": "ordinary",
        "entry_date": "2026-04-10", "narration": "n", "source_type": "s",
        "source_id": uuid.uuid7(), "posting_key": "k", "fingerprint": "f", "line_count": 2,
        "total": 500, "posted_at": FakeClock().now(), **more,
    }  # fmt: skip


@pytest.mark.parametrize(
    ("more", "sides", "message"),
    [
        ({}, [("1020", 500), ("4130", -500)], None),
        ({}, [("1020", 500), ("4130", -400)], "does not balance"),
        ({}, [("1020", 500)], "does not balance"),
        ({}, [], "does not balance"),
        ({"total": 600}, [("1020", 500), ("4130", -500)], "does not balance"),
        ({"entry_date": "2026-05-01"}, [], "date is not in the period"),
        ({"entry_type": "closing"}, [], "does not belong in this period"),
        ({}, [("1000", 500), ("4130", -500)], "posted to a heading"),
        ({}, [("2020", 500), ("4130", -500)], "sub-ledger does not fit"),
        ({}, [("3030", 500), ("4130", -500)], "belongs to another fund"),
    ],
)
def test_sql_cannot_write_a_wrong_entry(
    town: Town, more: dict[str, Any], sides: list[tuple[str, int]], message: str | None
) -> None:
    books = keep_books(town)
    row = entry_for(books, **more)

    def write() -> None:
        with town.app_db.society_transaction(context_for(books.society), FakeAccess()) as uow:
            uow.session.execute(insert(JournalEntry).values(row))
            if sides:
                uow.session.execute(insert(JournalLine).values(lines_for(books, row["id"], *sides)))

    if message is None:
        write()
        return
    with pytest.raises(DBAPIError, match=message):
        write()


def test_sql_cannot_change_or_add_to_a_posted_entry(town: Town, migrator: Any) -> None:
    books = keep_books(town)
    entry = uuid.UUID(books.enter("2026-04-10", *SALE))
    attempts: list[Executable] = [
        update(JournalLine).values(debit=1),
        update(JournalEntry).values(narration="x"),
        text("DELETE FROM accounting.journal_line"),
        text("DELETE FROM accounting.journal_entry"),
    ]
    for statement in attempts:
        with pytest.raises(DBAPIError, match="permission denied"):
            with town.app_db.society_transaction(context_for(books.society), FakeAccess()) as uow:
                uow.session.execute(statement)
    # Two more lines that balance each other.
    with pytest.raises(DBAPIError, match="is sealed"):
        with town.app_db.society_transaction(context_for(books.society), FakeAccess()) as uow:
            more = lines_for(books, entry, ("1020", 7), ("4130", -7))
            uow.session.execute(insert(JournalLine).values(more))
    # Not even the owner of the tables, who has every right on them.
    for statement in attempts:
        with pytest.raises(DBAPIError, match="never changes"):
            with migrator.begin() as connection:
                connection.execute(text("SET LOCAL row_security = on"))
                connection.execute(
                    text("SELECT set_config('app.society_id', :id, true)"),
                    {"id": str(books.society)},
                )
                connection.execute(statement)


def test_sql_cannot_reopen_or_skip_periods(town: Town) -> None:
    books = keep_books(town)
    for model, change, message in (
        (Period, {"status": "future"}, "cannot go from"),
        (FinancialYear, {"status": "closed", "closed_at": FakeClock().now()}, "not closed"),
    ):
        with pytest.raises(DBAPIError, match=message):
            with town.app_db.society_transaction(context_for(books.society), FakeAccess()) as uow:
                uow.session.execute(update(model).values(**change))


# Posting for other modules


def test_the_same_document_is_posted_once(town: Town, clock: FakeClock, app_db: Database) -> None:
    books = keep_books(town)

    def posting(amount: str, right: str = "4130") -> Posting:
        fund = uuid.UUID(books.fund("General"))
        value = Decimal(amount)
        return Posting(
            EntryType.ORDINARY,
            clock.now().date().replace(year=2026, month=4),
            "Invented",
            [
                Line(uuid.UUID(books.account("1020")), fund, debit=value),
                Line(uuid.UUID(books.account(right)), fund, credit=Decimal("5.00")),
            ],
            "test.document",
            source,
            "issue",
            prepared_by=None,
        )

    source = uuid.uuid7()
    with app_db.society_transaction(context_for(books.society), FakeAccess()) as uow:
        first = post(uow, clock, posting("5.00")).id
    with app_db.society_transaction(context_for(books.society), FakeAccess()) as uow:
        assert post(uow, clock, posting("5.00")).id == first
        with pytest.raises(PostingKeyReused):
            post(uow, clock, posting("5.00", right="4110"))
        with pytest.raises(NotBalanced):
            post(uow, clock, posting("6.00"))


# The chart, funds and deposits


def test_accounts_can_be_added_renamed_and_retired(town: Town) -> None:
    books = keep_books(town)
    send = books.accountant.inside
    new = {"code": "4140", "name": "Scrap", "type": "income", "parent_id": books.account("4100")}
    ok(send(books.society, "POST", "/accounts", new))
    refused(send(books.society, "POST", "/accounts", new), 409, "accounting.code_taken")
    wrong = {**new, "code": "4141", "parent_id": books.account("5000")}
    assert codes(send(books.society, "POST", "/accounts", wrong)) == {"wrong_heading"}
    books.learn()

    def change(code: str, **more: Any) -> Any:
        row = books.accounts[code]
        body = {key: row[key] for key in ("version", "name", "parent_id", "active")} | more
        return send(books.society, "PUT", f"/accounts/{row['id']}", body)

    books.enter("2026-04-10", ("1020", 5), ("4140", -5))
    refused(change("4140", active=False), 409, "accounting.account_in_use")
    refused(change("1110", active=False), 409, "accounting.account_in_use")
    refused(change("3030", active=False), 409, "accounting.account_in_use")
    ok(change("1110", name="Dues of members"))
    ok(change("4110", active=False))


def test_a_deposit_is_part_of_the_ledger(town: Town) -> None:
    books = keep_books(town)
    ok(
        books.accountant.inside(
            books.society,
            "POST",
            "/funds",
            {"name": "Painting", "purpose": "The outside", "account_code": "3060"},
        )
    )
    books.learn()
    body = {
        "fund_id": books.fund("Painting"),
        "bank": "Invented Bank",
        "reference": "FD-1",
        "principal": "1000.00",
        "rate": "7.1",
        "starts_on": "2026-04-10",
        "matures_on": "2027-04-10",
        "interest": "paid_out",
    }
    deposit = ok(books.accountant.inside(books.society, "POST", "/deposits", body)).json()
    twice = books.accountant.inside(books.society, "POST", "/deposits", body)
    refused(twice, 409, "accounting.certificate_known")
    of = ("investment", deposit["id"])
    wrong = books.body("2026-04-10", ("1210", 1000, "General", of), ("1020", -1000))
    found = books.accountant.inside(books.society, "POST", "/voucher-previews", wrong)
    assert {one["code"] for one in ok(found).json()["problems"]} == {"deposit_of_other_fund"}
    books.enter("2026-04-10", ("1210", 1000, "Painting", of), ("1020", -1000, "Painting"))
    (row,) = books.read("/deposits")["items"]
    assert (row["in_books"], row["rate"]) == ("1000.00", "7.1")
    parts = books.read(f"/accounts/{books.account('1210')}/sub-ledgers?as_of=2026-04-30")
    assert (parts["items"][0]["name"], parts["total"]) == ("Invented Bank, FD-1", "1000.00")


# Statements


def test_an_account_ledger_runs_on_over_pages(town: Town) -> None:
    books = keep_books(town)
    for day in ("2026-04-10", "2026-04-20", "2026-05-01", "2026-05-02"):
        books.enter(day, *SALE)
    path = f"/accounts/{books.account('1020')}/ledger?since=2026-04-15&until=2026-06-30&limit=2"
    first = books.read(path)
    assert (first["opening"], first["closing"]) == ("500.00", "2000.00")
    second = books.read(f"{path}&cursor={first['next_cursor']}")
    balances = [line["balance"] for page in (first, second) for line in page["items"]]
    assert balances == ["1000.00", "1500.00", "2000.00"]
    assert second["next_cursor"] is None


def test_a_statement_stays_inside_one_year(town: Town) -> None:
    books = keep_books(town)
    for query, code in (
        ("since=2026-03-01&until=2026-06-30", "one_year"),
        ("since=2026-07-01&until=2026-06-30", "after_end"),
        ("since=2029-04-01&until=2029-06-30", "no_year"),
    ):
        path = f"/reports/income-expenditure?{query}"
        assert codes(books.accountant.inside(books.society, "GET", path)) == {code}


def test_the_check_finds_what_got_past_the_database(town: Town, migrator: Any) -> None:
    books = keep_books(town)
    books.enter("2026-04-10", *SALE)
    books.close(1)
    assert books.failing_checks() == []
    with migrator.begin() as connection:
        # Somebody who owns the database can switch the protection off.
        for table in ("journal_line", "journal_entry"):
            connection.execute(text(f"ALTER TABLE accounting.{table} DISABLE TRIGGER USER"))
            connection.execute(text(f"ALTER TABLE accounting.{table} NO FORCE ROW LEVEL SECURITY"))
        connection.execute(text("UPDATE accounting.journal_entry SET narration = 'x'"))
        connection.execute(text("UPDATE accounting.journal_line SET debit = 501 WHERE debit = 500"))
        for table in ("journal_line", "journal_entry"):
            connection.execute(text(f"ALTER TABLE accounting.{table} ENABLE TRIGGER USER"))
            connection.execute(text(f"ALTER TABLE accounting.{table} FORCE ROW LEVEL SECURITY"))
    assert set(books.failing_checks()) == {"entries_balance", "trial_balance", "closed_periods"}
    readiness = books.read(f"/accounting-periods/{books.period(2)}/readiness")
    assert not all(one["ok"] for one in readiness["checks"])
    ok(books.step(2, "request-close"))
    refused(books.decide(books.treasurer), 409, "accounting.books_do_not_agree")


def test_books_of_two_societies_never_mix(town: Town) -> None:
    green = keep_books(town)
    green.enter("2026-04-10", *SALE)
    lake = town.society("Lake View")
    chair = green.chairman.inside(lake, "GET", "/journal-entries")
    refused(chair, 404, "resource.not_found")
    with town.app_db.society_transaction(context_for(lake), FakeAccess()) as uow:
        assert uow.session.scalars(select(JournalLine)).all() == []
        assert uow.session.scalars(select(Investment)).all() == []
