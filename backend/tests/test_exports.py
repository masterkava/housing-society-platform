"""The books as files, and the GST that members were charged."""

import csv
import io
import uuid
import zipfile
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from httpx2 import Response

from app.shared.tables import Table, to_csv
from tests.billing import Billing, set_up
from tests.test_expenses import Spending
from tests.test_payments import bounce, pay
from tests.town import Resident, Town, ok, refused

AUDITOR = "9000000009"
QUARTER = {"start": "2026-04-01", "end": "2026-06-30"}
FILES = {
    "journal", "trial-balance", "income-expenditure", "balance-sheet", "receipts-payments",
    "funds", "bills", "bill-lines", "credit-debit-notes", "dues", "gst-charged", "receipts",
    "vendor-bills", "vendor-payments", "tds", "gst-purchases",
}  # fmt: skip


def rows_of(content: bytes) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline="")))


def total(rows: list[dict[str, str]], column: str) -> Decimal:
    return sum((Decimal(row[column]) for row in rows), Decimal(0))


def export(who: Resident, society: uuid.UUID, **body: Any) -> Response:
    return who.inside(society, "POST", "/book-exports", QUARTER | body)


def test_a_file_keeps_every_letter_and_runs_no_formula() -> None:
    names = ("=1+1", "+91", "-5", "@name", " =2", "आशा, “A”\nsecond line")
    table = Table(("Name", "Amount", "Day"), [(n, Decimal("-1.50"), None) for n in names])
    content = to_csv(table)
    assert content.startswith(b"\xef\xbb\xbfName,Amount,Day\r\n")
    assert [row["Name"] for row in rows_of(content)] == [
        "'=1+1",
        "'+91",
        "'-5",
        "'@name",
        "' =2",
        "आशा, “A”\nsecond line",
    ]
    assert {row["Amount"] for row in rows_of(content)} == {"-1.50"}
    assert b"2026-04-01" in to_csv(Table(("Day",), [(date(2026, 4, 1),)]))


@pytest.fixture
def billing(town: Town) -> Billing:
    """A quarter with bills, a returned cheque, a corrected bill and vendors."""
    billing = set_up(town, months=3, gst_method="whole", bounce_charge="200")
    billing.head("Upkeep", {"method": "fixed", "amount": "4500"})
    billing.issue("2026-04-01")
    pay(billing, "bank_transfer", "2026-04-05", ("A-101", "5000"))
    bounce(billing, pay(billing, "cheque", "2026-04-06", ("A-102", "1000")), "2026-04-08")
    item = billing.account("A-101")["open_items"][0]
    half = [
        {"component_id": one["id"], "amount": str(Decimal(one["amount"]) / 2)}
        for one in item["components"]
        if one["kind"] == "principal"
    ]
    billing.adjust(
        "credit_note",
        "A-101",
        "2026-05-20",
        item_id=item["id"],
        cause="correction",
        amounts=half,
    )
    spending = Spending(town, billing.books)
    spending.bill("INV-1", "2026-04-10", "1000")
    spending.settle("2026-04-12")
    wrong = spending.bill("INV-2", "2026-05-02", "700")
    spending.take_back(f"/vendor-bills/{wrong['id']}", "2026-05-03")
    return billing


def test_the_files_agree_with_each_other_and_the_screen(town: Town, billing: Billing) -> None:
    society, books = billing.society, billing.books
    auditor = town.person(AUDITOR, society, "auditor")
    response = ok(export(auditor, society))
    assert response.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        files = {one.removesuffix(".csv"): rows_of(archive.read(one)) for one in archive.namelist()}
    assert files.keys() == FILES
    assert town.audited(society)[-1] == "accounting.books.exported"

    journal = files["journal"]
    assert total(journal, "Debit") == total(journal, "Credit") > 0
    # The journal alone gives the trial balance, account by account.
    for row in files["trial-balance"][:-1]:
        lines = [one for one in journal if one["Account code"] == row["Account code"]]
        net = total(lines, "Debit") - total(lines, "Credit")
        assert net == Decimal(row["Debit"]) - Decimal(row["Credit"]), row
        assert net == books.balance(row["Account code"], "2026-06-30")
    assert {row["Concerning"] for row in journal} > {"", "Bright Lights"}
    assert any(row["Takes back"] for row in journal)

    bills = files["bills"]
    assert len(bills) == 8
    for row in bills:
        parts = ("Charges", "Interest", "GST", "Rounding")
        assert sum(Decimal(row[one]) for one in parts) == Decimal(row["Total"])
    assert total(files["bill-lines"], "Amount") == total(bills, "Total")
    # What members owe, in the ledger and by age.
    dues = files["dues"]
    assert dues[-1]["Flat"] == "Total"
    assert total(dues[:-1], "Total") == Decimal(dues[-1]["Total"])
    screen = books.read("/dues-ageing?as_of=2026-06-30")
    assert Decimal(dues[-1]["Total"]) == Decimal(screen["total"])

    kinds = {row["Kind"] for row in files["credit-debit-notes"]}
    assert "credit_note" in kinds
    assert {row["State today"] for row in files["receipts"]} >= {"bounced"}
    assert total(files["receipts"], "Amount") == 6000
    states = [(row["Vendor's number"], row["State today"]) for row in files["vendor-bills"]]
    assert states == [("INV-1", "posted"), ("INV-2", "cancelled")]
    assert [row["State today"] for row in files["vendor-payments"]] == ["paid"]


def test_one_file_by_itself(town: Town, billing: Billing) -> None:
    response = ok(export(billing.books.treasurer, billing.society, file="journal"))
    assert response.headers["content-type"].startswith("text/csv")
    name = "journal-2026-04-01-to-2026-06-30.csv"
    assert response.headers["content-disposition"] == f'attachment; filename="{name}"'
    may = ok(export(billing.books.treasurer, billing.society, file="journal", start="2026-05-01"))
    assert 0 < len(rows_of(may.content)) < len(rows_of(response.content))
    assert {row["Date"][:7] for row in rows_of(may.content)} <= {"2026-05", "2026-06"}


def test_who_may_export_and_what_is_refused(town: Town, billing: Billing) -> None:
    society, books = billing.society, billing.books
    # The chairman reads the books on the screen. A copy of all of them is for whoever works on it.
    refused(export(books.chairman, society), 403, "access.denied")
    refused(export(billing.admin, society), 403, "access.denied")
    other = town.society("Lake View")
    refused(export(books.accountant, other), 404, "resource.not_found")
    for wrong, code in (
        ({"file": "secrets"}, "unknown_file"),
        ({"start": "2026-07-01"}, "after_end"),
        ({"start": "2026-03-31"}, "one_year"),
        ({"end": "2030-01-01"}, "no_year"),
    ):
        found = refused(export(books.accountant, society, **wrong), 422, "request.invalid")
        assert [one["code"] for one in found["errors"]] == [code]
    town.second_factor(books.accountant.session_id, fresh=False)
    refused(export(books.accountant, society), 401, "auth.step_up_needed")
    assert "accounting.books.exported" not in town.audited(society)
    # A society that is suspended can still take its books with it.
    town.set_status(society, "suspended")
    ok(export(books.treasurer, society))


# An auditor


def test_an_auditor_sees_the_books_and_members_and_writes_nothing(
    town: Town, billing: Billing
) -> None:
    society = billing.society
    auditor = town.person(AUDITOR, society, "auditor")
    for path in (
        "/reports/trial-balance?as_of=2026-06-30",
        "/journal-entries",
        "/invoices",
        "/payments",
        "/vendor-bills",
        "/vendor-payments",
        "/gst-charged?start=2026-04-01&end=2026-06-30",
        "/member-register",
        "/member-list?as_of=2026-06-30",
    ):
        ok(auditor.inside(society, "GET", path))
    for path in ("/audit-records", "/complaints", "/role-assignments"):
        refused(auditor.inside(society, "GET", path), 403, "access.denied")
    voucher = billing.books.body("2026-05-01", ("1010", 1), ("4010", -1))
    refused(auditor.inside(society, "POST", "/vouchers", voucher), 403, "access.denied")


# GST


def test_gst_charged_is_what_the_books_owe(billing: Billing) -> None:
    found = billing.read("/gst-charged?start=2026-04-01&end=2026-06-30")
    april, may = found["months"]
    # 8 bills of 8,000 at 18%.
    assert (april["month"], april["taxable"], april["tax"]) == (
        "2026-04-01",
        "64000.00",
        "11520.00",
    )
    assert (april["central"], april["state"]) == ("5760.00", "5760.00")
    assert (may["month"], may["taxable"], may["tax"]) == ("2026-05-01", "-4000.00", "-720.00")
    assert Decimal(found["total"]["tax"]) == -billing.books.balance("2110", "2026-06-30")
    assert found["total"]["exempt"] == "0.00"
    note = found["documents"][-1]
    assert (note["kind"], note["flat"], note["taxable"]) == ("credit_note", "A-101", "-4000.00")
    only_may = billing.read("/gst-charged?start=2026-05-01&end=2026-05-31")
    assert only_may["months"] == [may]
    wrong = billing.books.accountant.inside(
        billing.society, "GET", "/gst-charged?start=2026-06-01&end=2026-05-01"
    )
    refused(wrong, 422, "request.invalid")


def test_gst_that_only_a_later_bill_brings(town: Town) -> None:
    billing = set_up(town, months=3, gst_method="whole")
    billing.issue("2026-04-01")
    before = billing.read("/gst-charged?start=2026-04-01&end=2026-04-30")["total"]
    assert (before["taxable"], before["exempt"], before["tax"]) == ("0.00", "28000.00", "0.00")
    head = billing.head("Painting", {"method": "fixed", "amount": "5000"}, per="bill")
    billing.issue(
        "2026-04-01",
        kind="supplementary",
        head_ids=[head],
        reason="painting",
        bill_date="2026-05-05",
    )
    found = billing.read("/gst-charged?start=2026-04-01&end=2026-05-31")
    # A debit note taxes the first bill, so nothing stays exempt.
    assert found["total"]["exempt"] == "0.00"
    assert found["total"]["taxable"] == "68000.00"
    assert Decimal(found["total"]["tax"]) == -billing.books.balance("2110") == 12240


def test_a_society_without_gst_charged_none(town: Town) -> None:
    billing = set_up(town, months=3)
    billing.issue("2026-04-01")
    found = billing.read("/gst-charged?start=2026-04-01&end=2026-06-30")
    assert (found["months"], found["documents"], found["total"]["tax"]) == ([], [], "0.00")
