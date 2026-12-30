"""Statements of the bank against the books, through the API. Every statement here is invented."""

import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import pytest
from httpx2 import Response
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.billing import Billing, set_up
from tests.conftest import FakeAccess, context_for
from tests.test_payments import bounce, clear, owed, pay
from tests.town import WHY, Town, ok, refused

# Day, text and amount as the bank has it. Below zero is money that went out.
Row = tuple[str, str, str]


@dataclass
class Bank:
    billing: Billing
    account: str
    balance: Decimal = field(default=Decimal(0))

    def grid(self, *rows: Row, opening: Decimal | None = None) -> list[list[str]]:
        running = self.balance if opening is None else opening
        found = [["Date", "Narration", "Debit", "Credit", "Balance"]]
        for day, words, amount in rows:
            running += Decimal(amount)
            sides = ["", amount] if Decimal(amount) > 0 else [amount.lstrip("-"), ""]
            found.append([day, words, *sides, f"{running:.2f}"])
        return found

    def path(self, what: str) -> str:
        return f"/bank-accounts/{self.account}/{what}"

    def send(self, *rows: Row, opening: str | None = None, **more: Any) -> Response:
        grid = self.grid(*rows, opening=None if opening is None else Decimal(opening))
        body = {"rows": grid, "file_name": "invented.csv", **more}
        return self.billing.send("accountant", self.path("statements"), body)

    def add(self, *rows: Row, **more: Any) -> Any:
        done = ok(self.send(*rows, **more)).json()
        self.balance = Decimal(done["statement"]["closing"])
        return done

    def problem(self, *rows: Row, opening: str = "0", **more: Any) -> str | None:
        body = {"rows": self.grid(*rows, opening=Decimal(opening)), **more}
        found = self.billing.do("accountant", self.path("statement-check"), body)["problems"]
        return found[0]["code"] if found else None

    def shown(self) -> Any:
        return self.billing.read(f"/bank-accounts/{self.account}")

    def lines(self, show: str = "open", more: str = "") -> Any:
        return self.billing.read(self.path(f"statement-lines?show={show}{more}"))["items"]

    def line(self, words: str) -> Any:
        (found,) = [one for one in self.lines("all") if words in one["description"]]
        return found

    def items(self) -> Any:
        return self.billing.read(self.path("book-items"))["items"]

    def match(self, lines: list[Any], items: list[Any], who: str = "accountant") -> Response:
        ids = [[one["id"] for one in side] for side in (lines, items)]
        body = {"matches": [{"line_ids": ids[0], "item_ids": ids[1]}]}
        return self.billing.send(who, self.path("matches"), body)

    def figures(self, day: str) -> Any:
        return self.billing.read(self.path(f"reconciliation?as_of={day}"))

    def hand_in(self, day: str, note: str | None = None) -> Response:
        body = {"as_of": day, "note": note}
        return self.billing.send("accountant", self.path("reconciliations"), body)

    def decide(self, row: Any, what: str, who: str = "treasurer") -> Response:
        body = WHY if what in ("return", "reopen") else None
        return self.billing.send(who, f"/reconciliations/{row['id']}/{what}", body)

    def confirm(self, day: str, note: str | None = None) -> Any:
        return ok(self.decide(ok(self.hand_in(day, note)).json(), "complete")).json()


@pytest.fixture
def bank(town: Town) -> Bank:
    """April is billed, 3,500 a flat. The society has an account at the bank."""
    billing = set_up(town)
    billing.issue("2026-04-01")
    ledger = billing.books.account("1020")
    body = {"ledger_account_id": ledger, "bank_name": "Example Bank", "number_end": "0001"}
    return Bank(billing, billing.do("accountant", "/bank-accounts", body)["id"])


def transfer(bank: Bank, on: str, flat: str, amount: str = "3500", **more: Any) -> Any:
    return pay(bank.billing, "bank_transfer", on, (flat, amount), **more)


# Accounts


def test_an_account_of_the_books_is_described_once(bank: Bank) -> None:
    billing = bank.billing
    (row,) = [one for one in billing.read("/bank-accounts")["items"] if one["id"]]
    assert (row["code"], row["bank_name"], row["number_end"]) == ("1020", "Example Bank", "0001")
    assert (row["bank_balance"], row["started"]) == (None, None)
    body = {"bank_name": "Example Bank", "number_end": "0001"}
    again = {**body, "ledger_account_id": billing.books.account("1020")}
    refused(billing.send("accountant", "/bank-accounts", again), 409, "payments.bank_account_known")
    cash = {**body, "ledger_account_id": billing.books.account("1010")}
    refused(billing.send("accountant", "/bank-accounts", cash), 422, "request.invalid")
    # Nobody needs the whole number, and so nobody can enter it.
    whole = {**again, "number_end": "000000000001"}
    refused(billing.send("accountant", "/bank-accounts", whole), 422, "request.invalid")
    one = f"/bank-accounts/{bank.account}"
    changed = billing.do("accountant", one, {**body, "number_end": "0002", "version": 1}, "PUT")
    assert (changed["number_end"], changed["version"]) == ("0002", 2)
    old = {**body, "version": 1}
    assert billing.send("accountant", one, old, "PUT").status_code == 409
    # The committee reads, and does not add files.
    assert billing.read(one, billing.books.chairman)["number_end"] == "0002"
    for who in ("treasurer", "chairman"):
        refused(billing.send(who, "/bank-accounts", again), 403, "access.denied")


# Files


def test_a_file_is_looked_at_before_it_is_kept(bank: Bank) -> None:
    rows = ("02/04/2026", "UPI/1", "100"), ("03/04/2026", "Fee", "-30")
    body = {"rows": bank.grid(*rows)}
    found = bank.billing.do("accountant", bank.path("statement-check"), body)
    assert (found["line_count"], found["new_count"], found["problems"]) == (2, 2, [])
    assert (found["opening"], found["closing"]) == ("0.00", "70.00")
    assert (found["from_on"], found["until_on"]) == ("2026-04-02", "2026-04-03")
    assert [one["known"] for one in found["lines"]] == [False, False]
    assert bank.lines("all") == []


def test_files_may_overlap_and_no_line_comes_twice(bank: Bank) -> None:
    same = ("03/04/2026", "UPI/ASHA", "100")
    first = bank.add(("02/04/2026", "UPI/ONE", "50"), same, same)
    assert (first["statement"]["line_count"], first["statement"]["added"]) == (3, 3)
    # The next download starts on a day that is here already.
    again = bank.add(same, same, ("05/04/2026", "Fee", "-20"), opening="50")
    assert (again["statement"]["line_count"], again["statement"]["added"]) == (3, 1)
    assert [one["amount"] for one in bank.lines("all")] == ["-20.00", "100.00", "100.00", "50.00"]
    refused(bank.send(same, same, opening="50"), 409, "payments.statement_known")
    assert bank.shown()["bank_balance"] == "230.00"


def test_a_file_that_does_not_continue_the_last_one_is_refused(bank: Bank) -> None:
    bank.add(("02/04/2026", "A", "50"), ("08/04/2026", "B", "10"))
    # A week is missing, so the balances do not follow.
    assert bank.problem(("20/04/2026", "C", "5"), opening="75") == "gap"
    assert bank.problem(("20/04/2026", "C", "5"), opening="60") is None
    # The bank says something else about a day that is here: another account, or a changed file.
    assert bank.problem(("02/04/2026", "Z", "50"), ("08/04/2026", "B", "10")) == "overlap_differs"
    assert bank.problem(("05/04/2026", "Z", "50"), opening="50") == "overlap_differs"
    refused(bank.send(("20/04/2026", "C", "5"), opening="75"), 422, "request.invalid")


def test_days_that_make_no_sense_are_refused(bank: Bank) -> None:
    row = ("20/04/2026", "C", "5")
    assert bank.problem(("20/03/2026", "C", "5")) == "before_books"
    assert bank.problem(("16/01/2027", "C", "5")) == "in_future"
    assert bank.problem(row, from_on="2026-04-21") == "span_too_short"
    # A quiet month still counts as shown by the bank.
    bank.add(row, from_on="2026-04-01", until_on="2026-04-30")
    assert (bank.shown()["since"], bank.shown()["until"]) == ("2026-04-01", "2026-04-30")


def test_the_last_file_can_be_taken_back_and_added_again(bank: Bank) -> None:
    first = bank.add(("02/04/2026", "A", "50"))["statement"]
    second = bank.add(("03/04/2026", "WRONG", "50"))["statement"]
    path = "/bank-statements/{}/remove"
    earlier = bank.billing.send("accountant", path.format(first["id"]), WHY)
    refused(earlier, 409, "payments.not_the_latest_statement")
    ok(bank.billing.send("accountant", path.format(second["id"]), WHY))
    assert [one["description"] for one in bank.lines("all")] == ["A"]
    # The start relies on the first one.
    first_again = bank.billing.send("accountant", path.format(first["id"]), WHY)
    refused(first_again, 409, "payments.already_matched")
    bank.balance = Decimal(50)
    assert bank.add(("03/04/2026", "WRONG", "50"))["statement"]["added"] == 1


# Matching


def test_the_same_number_and_amount_is_matched_without_a_person(bank: Bank) -> None:
    payment = transfer(bank, "2026-04-05", "A-101", reference="UTR 412345678901")
    transfer(bank, "2026-04-05", "A-102", "3400", reference="412345678902")
    done = bank.add(
        ("06/04/2026", "UPI/412345678901/ASHA/oksbi", "3500"),
        # The number fits and the amount does not, which somebody has to look at.
        ("06/04/2026", "UPI/412345678902/BIMAL", "3500"),
    )
    assert done["matched"] == 1
    (line,) = bank.lines("matched")
    assert (line["match"]["how"], line["match"]["locked"]) == ("reference", False)
    (item,) = line["match"]["items"]
    assert (item["payment_id"], item["amount"]) == (payment["id"], "3500.00")
    assert "A-101" in item["who"]
    path = f"/payments/{payment['id']}"
    assert bank.billing.read(path)["in_bank_on"] == "2026-04-06"
    (left,) = bank.lines()
    assert left["suggestions"] == []
    # Taken back, it is only a suggestion again.
    undo = f"/bank-matches/{line['match']['id']}/undo"
    ok(bank.billing.send("accountant", undo))
    refused(bank.billing.send("accountant", undo), 409, "payments.already_matched")
    assert bank.billing.read(path)["in_bank_on"] is None
    (fit,) = bank.line("412345678901")["suggestions"]
    assert (fit["clear"], fit["same_reference"], fit["kind"]) == (True, True, "entry")
    assert bank.billing.do("accountant", bank.path("match-again"))["matched"] == 1
    bank.billing.sound()


def test_what_only_looks_alike_is_left_to_a_person(bank: Bank) -> None:
    for flat in ("A-101", "A-102"):
        transfer(bank, "2026-04-05", flat, reference=f"REF {flat}")
    assert bank.add(("06/04/2026", "NEFT EXAMPLE", "3500"))["matched"] == 0
    (line,) = bank.lines()
    assert [one["clear"] for one in line["suggestions"]] == [False, False]
    items = bank.items()
    refused(bank.match([line], items), 409, "payments.sides_differ")
    refused(bank.match([line], []), 409, "payments.nothing_to_match")
    refused(bank.match([line], items[:1], "treasurer"), 403, "access.denied")
    ok(bank.match([line], items[:1]))
    refused(bank.match([line], items[1:]), 409, "payments.already_matched")
    assert [one["id"] for one in bank.items()] == [items[1]["id"]]
    assert bank.lines("matched")[0]["match"]["how"] == "person"
    bank.billing.sound()


def test_several_movements_can_be_one(bank: Bank) -> None:
    """A slip with the cheques of two flats is one line at the bank."""
    for flat in ("A-101", "A-102"):
        cheque = pay(
            bank.billing, "cheque", "2026-04-05", (flat, "3500"), reference=f"000{flat[-3:]}"
        )
        clear(bank.billing, cheque, "2026-04-07")
    bank.add(("07/04/2026", "CLG 2 CHQ", "7000"), ("08/04/2026", "WRONG", "9"),
             ("09/04/2026", "WRONG TAKEN BACK", "-9"))  # fmt: skip
    ok(bank.match([bank.line("CLG")], bank.items()))
    # Two lines that cancel each other never were in the books.
    ok(bank.match([one for one in bank.lines() if "WRONG" in one["description"]], []))
    assert (bank.lines(), bank.items()) == ([], [])
    assert bank.shown()["lines_open"] == bank.shown()["items_open"] == 0
    bank.billing.sound()


def test_an_entry_and_its_reversal_cancel_each_other(bank: Bank) -> None:
    books = bank.billing.books
    entry = books.enter("2026-04-05", ("1020", 900), ("4010", -900))
    back = {"entry_date": "2026-04-06", "reason": "entered by mistake"}
    voucher = bank.billing.do("accountant", f"/journal-entries/{entry}/reversal", back)
    ok(books.approve(voucher["id"]))
    bank.add(("06/04/2026", "Interest", "900"), opening="0")
    first, second = bank.items()
    assert (first["cancels_with"], second["cancels_with"]) == (second["id"], first["id"])
    # So they are not offered for the line of the bank.
    assert bank.line("Interest")["suggestions"] == []
    ok(bank.match([], [first, second]))
    assert bank.items() == []


# From the bank into the books


def test_money_that_only_the_bank_has_becomes_a_receipt(bank: Bank) -> None:
    billing = bank.billing
    bank.add(("06/04/2026", "UPI/412345678901/ASHA", "3500"), ("07/04/2026", "Fee", "-118"))
    line = bank.line("UPI")
    path = f"/statement-lines/{line['id']}/receipt"
    shares = [{"unit_id": billing.units["A-101"], "amount": "3500"}]
    refused(billing.send("treasurer", path, {"shares": shares}), 403, "access.denied")
    payment = billing.do("accountant", path, {"shares": shares})
    assert (payment["received_on"], payment["in_bank_on"]) == ("2026-04-06", "2026-04-06")
    assert len(payment["receipts"]) == 1
    assert owed(billing, "A-101") == ("0.00", "0.00")
    assert bank.line("UPI")["match"]["how"] == "recorded"
    again = billing.send("accountant", path, {"shares": shares})
    refused(again, 409, "payments.already_matched")
    out = f"/statement-lines/{bank.line('Fee')['id']}/receipt"
    refused(billing.send("accountant", out, {"shares": shares}), 422, "request.invalid")
    billing.sound()


def test_a_payment_is_not_recorded_twice(bank: Bank) -> None:
    transfer(bank, "2026-04-05", "A-101", reference="paid by Asha")
    bank.add(("06/04/2026", "NEFT EXAMPLE", "3500"))
    line = bank.lines()[0]
    body = {"shares": [{"unit_id": bank.billing.units["A-102"], "amount": "3500"}]}
    path = f"/statement-lines/{line['id']}/receipt"
    refused(bank.billing.send("accountant", path, body), 409, "payments.may_be_recorded")
    # Unless somebody has looked.
    bank.billing.do("accountant", path, {**body, "not_the_same": True})
    assert bank.lines() == []
    assert len(bank.items()) == 1


def test_a_line_shows_that_a_cheque_has_cleared(bank: Bank) -> None:
    billing = bank.billing
    payment = pay(billing, "cheque", "2026-04-05", ("A-101", "3500"))
    bank.add(("08/04/2026", "CLG CHQ 000123", "3500"))
    (fit,) = bank.lines()[0]["suggestions"]
    assert (fit["kind"], fit["payment_id"], fit["clear"], fit["taken_by_me"]) == (
        "cheque", payment["id"], True, True,
    )  # fmt: skip
    path = f"/statement-lines/{bank.lines()[0]['id']}/clear-cheque"
    body = {"payment_id": payment["id"]}
    own = billing.send("accountant", path, body)
    refused(own, 403, "accounting.second_person_needed")
    after = billing.do("treasurer", path, body)
    assert (after["status"], after["in_bank_on"]) == ("cleared", "2026-04-08")
    # And then it comes back after all.
    bank.add(("10/04/2026", "RTN CHQ 000123 FUNDS INSUFFICIENT", "-3500"))
    (fit,) = bank.lines()[0]["suggestions"]
    assert (fit["kind"], fit["payment_id"]) == ("returned", payment["id"])
    bounce(billing, payment, "2026-04-10", charge=False)
    ok(bank.match(bank.lines(), bank.items()))
    billing.sound()


def test_charges_of_the_bank_become_vouchers_for_another_person(bank: Bank) -> None:
    billing, books = bank.billing, bank.billing.books
    bank.add(("06/04/2026", "Fee one", "-118"), ("07/04/2026", "Fee two", "-59"))
    expense = next(
        one for one in books.accounts.values()
        if one["type"] == "expense" and not one["heading"] and one["active"]
    )  # fmt: skip
    body = {
        "line_ids": [one["id"] for one in bank.lines()],
        "account_id": expense["id"],
        "narration": "Bank charges",
    }
    path = bank.path("line-vouchers")
    wrong = {**body, "account_id": books.account("1010")}
    refused(billing.send("accountant", path, wrong), 422, "request.invalid")
    assert billing.do("accountant", path, body)["matched"] == 2
    # Not twice, while they wait.
    refused(billing.send("accountant", path, body), 409, "payments.already_matched")
    vouchers = [one["voucher_id"] for one in bank.lines()]
    assert all(vouchers)
    assert bank.lines()[0]["match"] is None
    refused(books.approve(vouchers[0], books.accountant), 403, "access.denied")
    for voucher in vouchers:
        ok(books.approve(voucher))
    assert billing.do("accountant", bank.path("match-again"))["matched"] == 2
    assert {one["match"]["how"] for one in bank.lines("matched")} == {"voucher"}
    assert books.balance(expense["code"]) == 177
    billing.sound()


# The start


def test_what_was_on_the_way_when_the_statements_began(bank: Bank) -> None:
    """The bank had 10,000. The books brought 9,200: a cheque of 800 had not been presented. A
    transfer of 3,500 on the first day of May came to the bank in May."""
    billing, books = bank.billing, bank.billing.books
    books.enter("2026-04-01", ("1020", 9200), ("4010", -9200))
    transfer(bank, "2026-04-30", "A-101", reference="412345678901")
    bank.add(
        ("02/05/2026", "UPI/412345678999", "3500"), ("04/05/2026", "CHQ PAID 000777", "-800"),
        opening="10000", from_on="2026-05-01",
    )  # fmt: skip
    assert (bank.shown()["started"], bank.shown()["bank_balance"]) == (False, "12700.00")
    refused(bank.hand_in("2026-05-04", "early"), 409, "payments.start_missing")
    check = billing.do("accountant", bank.path("start-check"), {})
    assert (check["bank_balance"], check["book_balance"]) == ("10000.00", "12700.00")
    assert check["difference"] == "-2700.00"
    late = next(one["id"] for one in check["items"] if one["amount"] == "3500.00")
    cheque = {
        "on": "2026-03-28", "amount": "-800", "description": "Lift company", "reference": "000777",
    }  # fmt: skip
    half = {"waiting": [late]}
    refused(billing.send("accountant", bank.path("start"), half), 409, "payments.start_differs")
    body = {**half, "carried": [cheque]}
    found = billing.do("accountant", bank.path("start-check"), body)
    assert (found["difference"], found["on_the_way"]) == ("0.00", "2700.00")
    ok(billing.send("accountant", bank.path("start"), body))
    refused(billing.send("accountant", bank.path("start"), body), 409, "payments.already_matched")
    assert bank.shown()["items_open"] == 2
    figures = bank.figures("2026-05-01")
    assert (figures["book_balance"], figures["bank_balance"]) == ("12700.00", "10000.00")
    assert figures["not_received"]["total"] == "3500.00"
    assert figures["not_paid"]["total"] == "800.00"
    assert figures["difference"] == "0.00"
    # The old cheque is recognised by its number.
    assert billing.do("accountant", bank.path("match-again"))["matched"] == 1
    # From here on the start cannot be taken back.
    again = billing.send("accountant", bank.path("start-again"))
    refused(again, 409, "payments.already_matched")
    billing.sound()


def test_a_start_can_be_done_again(bank: Bank) -> None:
    bank.billing.books.enter("2026-04-01", ("1020", 500), ("4010", -500))
    bank.add(("02/05/2026", "A", "10"), opening="500")
    assert bank.shown()["started"] is True
    ok(bank.billing.send("accountant", bank.path("start-again")))
    assert bank.shown()["started"] is False
    missing = bank.billing.send("accountant", bank.path("start-again"))
    refused(missing, 409, "payments.start_missing")
    ok(bank.billing.send("accountant", bank.path("start"), {}))


# Reconciliation


def test_a_month_is_confirmed_by_two_people(bank: Bank) -> None:
    billing = bank.billing
    transfer(bank, "2026-04-05", "A-101", reference="412345678901")
    transfer(bank, "2026-04-30", "A-102", reference="412345678902")
    bank.add(
        ("06/04/2026", "UPI/412345678901", "3500"), ("30/04/2026", "Fee", "-118"),
        ("01/05/2026", "UPI/412345678902", "3500"),
    )  # fmt: skip
    figures = bank.figures("2026-04-30")
    assert {
        name: figures[name]
        for name in ("book_balance", "bank_balance", "difference", "unexplained")
    } == {
        "book_balance": "7000.00", "bank_balance": "3382.00", "difference": "0.00",
        "unexplained": 1,
    }  # fmt: skip
    # Matched, but only since the first of May.
    assert [one["amount"] for one in figures["not_received"]["rows"]] == ["3500.00"]
    assert [one["text"] for one in figures["only_out"]["rows"]] == ["Fee"]
    refused(bank.hand_in("2026-04-30"), 422, "request.invalid")
    refused(bank.hand_in("2026-06-30", "why"), 422, "request.invalid")
    row = ok(bank.hand_in("2026-04-30", "The fee is entered in May")).json()
    assert (row["status"], row["prepared_by_me"]) == ("submitted", True)
    assert bank.shown()["waiting"] == row["id"]
    refused(bank.hand_in("2026-05-01", "why"), 409, "payments.reconciliation_waiting")
    refused(bank.decide(row, "complete", "accountant"), 403, "access.denied")
    returned = ok(bank.decide(row, "return")).json()
    assert (returned["status"], returned["reason"]) == ("returned", WHY["reason"])
    refused(bank.decide(row, "complete"), 409, "payments.reconciliation_not_in_this_state")

    done = bank.confirm("2026-04-30", "The fee is entered in May")
    assert (done["status"], done["books_changed"]) == ("completed", False)
    assert bank.shown()["reconciled_until"] == "2026-04-30"
    refused(bank.hand_in("2026-04-30", "why"), 409, "payments.already_reconciled")
    # What it relies on is locked, and what reaches into May is not.
    locked = {one["amount"] + one["on"]: one["match"]["locked"] for one in bank.lines("matched")}
    assert locked == {"3500.002026-04-06": True, "3500.002026-05-01": False}
    for line in bank.lines("matched"):
        undone = billing.send("accountant", f"/bank-matches/{line['match']['id']}/undo")
        if line["match"]["locked"]:
            refused(undone, 409, "payments.already_reconciled")
        else:
            ok(undone)
    # Something from before is entered later: the old paper stays, and says so.
    transfer(bank, "2026-04-20", "B-101", "1000", reference="late")
    after = billing.read(f"/reconciliations/{done['id']}")
    assert (after["books_changed"], after["figures"]["book_balance"]) == (True, "7000.00")
    billing.sound()


def test_a_completed_one_is_opened_again_from_the_last(bank: Bank) -> None:
    transfer(bank, "2026-04-05", "A-101", reference="412345678901")
    bank.add(("06/04/2026", "UPI/412345678901", "3500"), ("06/05/2026", "In", "10"),
             ("07/05/2026", "Out", "-10"))  # fmt: skip
    april, may = bank.confirm("2026-04-30"), None
    ok(bank.match(bank.lines(), []))
    may = bank.confirm("2026-05-07")
    refused(bank.decide(april, "reopen"), 409, "payments.reconciliation_not_in_this_state")
    for row in (may, april):
        assert ok(bank.decide(row, "reopen")).json()["status"] == "reopened"
    match = bank.line("UPI")["match"]
    assert match["locked"] is False
    ok(bank.billing.send("accountant", f"/bank-matches/{match['id']}/undo"))


def test_nothing_changes_between_preparing_and_confirming(bank: Bank) -> None:
    transfer(bank, "2026-04-05", "A-101", reference="412345678901")
    bank.add(("06/04/2026", "UPI/412345678901", "3500"))
    row = ok(bank.hand_in("2026-04-06")).json()
    transfer(bank, "2026-04-06", "A-102", reference="one more")
    refused(bank.decide(row, "complete"), 409, "payments.figures_changed")
    ok(bank.billing.send("accountant", f"/reconciliations/{row['id']}/withdraw"))
    bank.confirm("2026-04-06")


def test_a_line_added_to_a_confirmed_time_is_refused(bank: Bank) -> None:
    bank.add(("06/04/2026", "A", "10"), until_on="2026-04-06")
    bank.confirm("2026-04-06", "to be entered")
    late = ("06/04/2026", "A", "10"), ("06/04/2026", "LATE", "5")
    assert bank.problem(*late) == "reconciled"
    path = f"/bank-statements/{bank.billing.read(bank.path('statements'))['items'][0]['id']}/remove"
    refused(bank.billing.send("accountant", path, WHY), 409, "payments.already_reconciled")


# The month end, and the database


def notes(bank: Bank, number: int = 1) -> dict[str, bool]:
    period = bank.billing.books.period(number)
    found = bank.billing.read(f"/accounting-periods/{period}/readiness")
    return {one["key"]: one["ok"] for one in found["notes"]}


def test_closing_a_month_says_whether_the_bank_confirmed_it(bank: Bank) -> None:
    """It warns. A society whose bank is late can still close."""
    bank.add(("06/04/2026", "A", "10"), until_on="2026-04-30")
    assert notes(bank)["bank_confirmed"] is False
    bank.confirm("2026-04-30", "to be entered")
    assert notes(bank)["bank_confirmed"] is True
    assert notes(bank, 2)["bank_confirmed"] is False


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE payments.match_line SET amount = amount + 1 WHERE statement_line_id IS NOT NULL",
        "UPDATE payments.match_line SET undone_at = now()",
        "UPDATE payments.reconciliation_match SET undone_at = now()",
        "UPDATE payments.statement_line SET amount = amount + 1",
    ],
)
def test_the_database_keeps_what_was_matched(town: Town, bank: Bank, change: str) -> None:
    transfer(bank, "2026-04-05", "A-101", reference="412345678901")
    bank.add(("06/04/2026", "UPI/412345678901", "3500"))
    bank.confirm("2026-04-06")
    context = context_for(bank.billing.society)
    with (
        pytest.raises(DBAPIError),
        town.app_db.society_transaction(context, FakeAccess()) as uow,
    ):
        uow.session.execute(text(change))


def test_another_society_sees_nothing(town: Town, bank: Bank) -> None:
    bank.add(("06/04/2026", "A", "10"))
    other = town.society("Blue Hills")
    stranger = town.person("+919000000077", other, "accountant")
    path = f"/bank-accounts/{bank.account}"
    assert stranger.inside(bank.billing.society, "GET", path).status_code in (403, 404)
    assert stranger.inside(other, "GET", path).status_code == 404
    unknown = f"/statement-lines/{uuid.uuid4()}/receipt"
    assert stranger.inside(other, "POST", unknown, {"shares": []}).status_code == 404
