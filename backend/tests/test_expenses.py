"""Vendors, their bills and what is paid to them. Rows of the posting matrix are named."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from httpx2 import Response
from sqlalchemy import text, update
from sqlalchemy.exc import DBAPIError

from app.modules.access.infrastructure.tables import RoleAssignment
from app.modules.accounting.infrastructure.tables import Voucher
from app.modules.expenses.domain.figures import BillLine, Withheld, by_fund, part_of, take, work_out
from app.modules.expenses.domain.vendors import is_ifsc, is_pan, number_key, pan_of_gstin
from app.modules.expenses.domain.withholding import RULES, Rule, deposit_due, fiscal_year, rules_on
from tests.books import Bookkeeping, LineOf, keep_books
from tests.conftest import FakeAccess, context_for
from tests.files import PDF, send_file
from tests.town import WHY, Resident, Town, ok, refused

MEENA = "9000000012"
PAN = "AAAFB1234C"
REPAIR = "Repair and maintenance fund"
SPAN = "start=2026-04-01&end=2027-03-31"


@dataclass
class Spending:
    town: Town
    books: Bookkeeping
    vendors: dict[str, str] = field(default_factory=dict)

    @property
    def society(self) -> uuid.UUID:
        return self.books.society

    def send(
        self, who: str | Resident, path: str, body: Any = None, method: str = "POST"
    ) -> Response:
        resident: Resident = getattr(self.books, who) if isinstance(who, str) else who
        response: Response = resident.client.request(
            method,
            f"/api/v1/societies/{self.society}{path}",
            json=body,
            headers={
                "Authorization": f"Bearer {resident.token}",
                "Idempotency-Key": str(uuid.uuid4()),
            },
        )
        return response

    def do(self, who: str | Resident, path: str, body: Any = None, method: str = "POST") -> Any:
        return ok(self.send(who, path, body, method)).json()

    def read(self, path: str) -> Any:
        return self.books.read(path)

    # Vendors and rules

    def vendor(self, name: str = "Bright Lights", **more: Any) -> str:
        if name not in self.vendors:
            found = self.do("accountant", "/vendors", {"name": name, "pan": PAN, **more})
            self.vendors[name] = found["id"]
        return self.vendors[name]

    def rules(self, **values: Any) -> None:
        body = {"decision": "meeting of 1 April", **values}
        found = self.do("accountant", "/expense-policies", body)
        self.do("chairman", f"/expense-policies/{found['proposed']['id']}/approve")

    # Bills

    def line(self, amount: str, account: str | None = "5060", fund: str = "General") -> Any:
        return {
            "account_id": self.books.account(account) if account else None,
            "fund_id": self.books.fund(fund),
            "amount": amount,
        }

    def body(self, number: str, on: str, amount: str, **more: Any) -> dict[str, Any]:
        """One line, without tax, unless said otherwise."""
        return {
            "vendor_id": self.vendor(),
            "their_number": number,
            "invoice_date": on,
            "narration": "Lamps",
            "lines": [self.line(amount)],
            "total": amount,
            **more,
        }

    def hand_in(self, number: str, on: str, amount: str, **more: Any) -> Any:
        body = self.body(number, on, amount, **more)
        bill = self.do("accountant", "/vendor-bills", body)
        return self.do("accountant", f"/vendor-bills/{bill['id']}/submit")

    def bill(self, number: str, on: str, amount: str, **more: Any) -> Any:
        """Posted."""
        bill = self.hand_in(number, on, amount, **more)
        return self.do("treasurer", f"/vendor-bills/{bill['id']}/approve")

    def preview(self, number: str, on: str, amount: str, **more: Any) -> Any:
        return self.do("accountant", "/vendor-bills/preview", self.body(number, on, amount, **more))

    # Payments

    def asked(self, kind: str, method: str = "bank_transfer", **more: Any) -> Any:
        code = "1010" if method == "cash" else "1020"
        body = {
            "kind": kind,
            "method": method,
            "money_account_id": self.books.account(code),
            "purpose": "As agreed",
            **more,
        }
        if kind != "tax":
            body.setdefault("vendor_id", self.vendor())
        return self.do("accountant", "/vendor-payments", body)

    def paid(self, payment: Any, on: str) -> Any:
        path = f"/vendor-payments/{payment['id']}"
        self.do("treasurer", f"{path}/approve")
        body = {"paid_on": on, "reference": "UTR 1"}
        return self.do("accountant", f"{path}/record-paid", body)

    def settle(self, on: str, *amounts: str) -> Any:
        """Pays what is owed to the first vendor: all of it, or so much of each."""
        rows = self.read(f"/payables?vendor_id={self.vendor()}")["items"]
        wanted = amounts or [one["free"] for one in rows]
        items = [
            {"item_id": one["id"], "amount": amount}
            for one, amount in zip(rows, wanted, strict=False)
        ]
        return self.paid(self.asked("bills", items=items), on)

    def advance(self, on: str, amount: str, **more: Any) -> Any:
        body = {"fund_id": self.books.fund("General"), "amount": amount, **more}
        return self.paid(self.asked("advance", **body), on)

    def take_back(self, path: str, on: str) -> Any:
        self.do("accountant", f"{path}/request-cancel", {"on": on, **WHY})
        return self.do("treasurer", f"{path}/cancel")

    # What came of it

    def balances(self, *codes: str) -> list[Decimal]:
        return [self.books.balance(code) for code in codes]

    def owed(self, name: str = "Bright Lights") -> tuple[str, str, str]:
        found = self.read(f"/vendors/{self.vendors[name]}")
        return found["owed"], found["held_back"], found["advance"]

    def sound(self) -> None:
        """The register of vendors is the ledger, in the check and in the ageing report."""
        assert self.books.failing_checks() == []
        ageing = self.read("/vendor-ageing?as_of=2027-03-31")
        for name in ("owed", "held_back", "advance"):
            assert ageing["totals"][name] == ageing[f"{name}_in_books"]


@pytest.fixture
def spending(town: Town) -> Spending:
    return Spending(town, keep_books(town, months=10))


def problems(found: Any) -> set[tuple[str, str]]:
    return {(one["field"], one["code"]) for one in found["problems"]}


def errors(response: Response) -> set[tuple[str, str]]:
    return {
        (one["field"], one["code"]) for one in refused(response, 422, "request.invalid")["errors"]
    }


# The two people


def test_a_bill_is_owed_once_somebody_else_approves_it(spending: Spending) -> None:
    """Row "Vendor invoice approved", with tax that is part of the cost."""
    lines = [{**spending.line("10000"), "gst_rate": "18"}]
    bill = spending.hand_in(
        "A/1", "2026-05-02", "11800", lines=lines, tds_rule="contract", retention="500",
        retention_due_on="2026-12-31",
    )  # fmt: skip
    assert (bill["status"], bill["tds"], bill["payable"]) == ("submitted", "200.00", "11100.00")
    assert spending.balances("2020", "5060") == [0, 0]
    refused(
        spending.send("accountant", f"/vendor-bills/{bill['id']}/approve"), 403, "access.denied"
    )
    posted = spending.do("treasurer", f"/vendor-bills/{bill['id']}/approve")
    assert (posted["status"], posted["number"]) == ("posted", "VB/2026-27/00001")
    assert (posted["prepared_by_me"], posted["approved_by_me"]) == (False, True)
    assert spending.balances("5060", "2020", "2130") == [11800, -11100, -200]
    assert spending.owed() == ("11100.00", "500.00", "0.00")
    again = spending.send("treasurer", f"/vendor-bills/{bill['id']}/approve")
    refused(again, 409, "expenses.not_in_this_state")
    spending.sound()


def with_both_offices(spending: Spending) -> Resident:
    """In a small society the treasurer may also keep the books."""
    treasurer = spending.books.treasurer
    with spending.town.app_db.society_transaction(
        context_for(spending.society), FakeAccess()
    ) as uow:
        uow.session.add(
            RoleAssignment(
                id=uuid.uuid7(),
                society_id=spending.society,
                membership_id=treasurer.membership,
                role="accountant",
                status="active",
                reason="test",
                proposed_at=spending.town.clock.now(),
            )
        )
    return treasurer


def test_nobody_approves_their_own_document(spending: Spending) -> None:
    """Somebody with both offices, in a society that decided nothing about small amounts."""
    both = with_both_offices(spending)
    bill = spending.do(both, "/vendor-bills", spending.body("1", "2026-05-02", "100"))
    spending.do(both, f"/vendor-bills/{bill['id']}/submit")
    refused(
        spending.send(both, f"/vendor-bills/{bill['id']}/approve"),
        403,
        "accounting.second_person_needed",
    )
    # Nor when somebody else handed in what they typed.
    spending.do("accountant", f"/vendor-bills/{bill['id']}/withdraw")
    spending.do("accountant", f"/vendor-bills/{bill['id']}/submit")
    refused(
        spending.send(both, f"/vendor-bills/{bill['id']}/approve"),
        403,
        "accounting.second_person_needed",
    )
    body = {
        "kind": "advance",
        "method": "cash",
        "money_account_id": spending.books.account("1010"),
        "purpose": "Lamps",
        "vendor_id": spending.vendor(),
        "fund_id": spending.books.fund("General"),
        "amount": "100",
    }
    payment = spending.do(both, "/vendor-payments", body)
    refused(
        spending.send(both, f"/vendor-payments/{payment['id']}/approve"),
        403,
        "accounting.second_person_needed",
    )


def test_a_small_amount_needs_one_person_if_the_society_decided_so(spending: Spending) -> None:
    both = with_both_offices(spending)
    spending.rules(alone_up_to="500")

    def attempt(number: str, amount: str) -> Response:
        body = spending.body(number, "2026-05-02", amount)
        bill = spending.do(both, "/vendor-bills", body)
        spending.do(both, f"/vendor-bills/{bill['id']}/submit")
        return spending.send(both, f"/vendor-bills/{bill['id']}/approve")

    small = ok(attempt("1", "500")).json()
    assert (small["status"], small["alone"]) == ("posted", True)
    refused(attempt("2", "500.01"), 403, "accounting.second_person_needed")
    assert "expenses.invoice.approved_alone" in spending.town.audited(spending.society)
    spending.sound()


def test_the_database_refuses_one_person_too(spending: Spending) -> None:
    bill = spending.hand_in("1", "2026-05-02", "100")
    with (
        pytest.raises(DBAPIError, match="second_person"),
        spending.town.app_db.society_transaction(
            context_for(spending.society), FakeAccess()
        ) as uow,
    ):
        uow.session.execute(
            text(
                "UPDATE expenses.vendor_invoice SET approved_by = submitted_by, version = 9"
                " WHERE id = :id"
            ),
            {"id": bill["id"]},
        )


def test_a_large_amount_needs_a_second_office(spending: Spending) -> None:
    spending.rules(second_above="1000")
    bill = spending.hand_in("1", "2026-05-02", "1000.01")
    assert bill["second_reasons"] == ["above_limit"]
    path = f"/vendor-bills/{bill['id']}"
    refused(spending.send("chairman", f"{path}/second"), 409, "expenses.not_in_this_state")
    waiting = spending.do("treasurer", f"{path}/approve")
    assert waiting["status"] == "seconding"
    assert spending.balances("2020") == [0]
    refused(spending.send("treasurer", f"{path}/second"), 403, "access.denied")
    assert spending.do("chairman", f"{path}/second")["status"] == "posted"
    # The payment of it is a decision of its own.
    items = spending.read("/payables")["items"]
    payment = spending.asked("bills", items=[{"item_id": items[0]["id"], "amount": "1000.01"}])
    path = f"/vendor-payments/{payment['id']}"
    assert spending.do("treasurer", f"{path}/approve")["status"] == "seconding"
    early = {"paid_on": "2026-05-03", "reference": "1"}
    refused(
        spending.send("accountant", f"{path}/record-paid", early), 409, "expenses.not_in_this_state"
    )
    assert spending.do("chairman", f"{path}/second")["status"] == "approved"
    assert spending.do("accountant", f"{path}/record-paid", early)["status"] == "paid"
    spending.sound()


def test_the_rules_are_agreed_by_another_office(spending: Spending) -> None:
    before = spending.read("/expense-policy")
    assert (before["decision"], before["alone_up_to"], before["restricted_second"]) == (
        None, None, True,
    )  # fmt: skip
    body = {"decision": "meeting", "alone_up_to": "900", "second_above": "800"}
    assert errors(spending.send("accountant", "/expense-policies", body)) == {
        ("body.alone_up_to", "above_second")
    }
    found = spending.do("accountant", "/expense-policies", {**body, "alone_up_to": "500"})
    path = f"/expense-policies/{found['proposed']['id']}"
    refused(spending.send("treasurer", f"{path}/approve"), 403, "access.denied")
    refused(
        spending.send("accountant", "/expense-policies", {"decision": "meeting"}),
        409,
        "expenses.already_proposed",
    )
    assert spending.do("chairman", f"{path}/refuse", WHY)["proposed"] is None
    assert spending.read("/expense-policy")["alone_up_to"] is None


# Tax


def test_tax_is_kept_back_from_an_advance_and_not_again_from_the_bill(spending: Spending) -> None:
    """Rows "Vendor advance paid" and "Vendor advance used"."""
    paid = spending.advance("2026-05-02", "10000", tds_rule="contract")
    assert (paid["amount"], paid["tds"], paid["net"]) == ("10000.00", "200.00", "9800.00")
    assert spending.balances("1130", "2130", "1020") == [10000, -200, -9800]
    bill = spending.bill("1", "2026-06-02", "50000", tds_rule="contract")
    # 2% of 40,000. The other 10,000 was taxed when it was paid.
    assert (bill["tds"], bill["advance_used"], bill["payable"]) == (
        "800.00", "10000.00", "39200.00",
    )  # fmt: skip
    assert spending.balances("1130", "2130", "2020") == [0, -1000, -39200]
    register = spending.read(f"/tds-register?{SPAN}")
    assert [(one["base"], one["amount"], one["pan"]) for one in register["items"]] == [
        ("10000.00", "200.00", PAN), ("40000.00", "800.00", PAN),
    ]  # fmt: skip
    assert register["total"] == "1000.00"
    spending.sound()


def test_an_advance_without_tax_is_taxed_on_the_bill(spending: Spending) -> None:
    spending.advance("2026-05-02", "10000")
    bill = spending.bill("1", "2026-06-02", "50000", tds_rule="contract")
    assert (bill["tds"], bill["advance_used"], bill["payable"]) == (
        "1000.00", "10000.00", "39000.00",
    )  # fmt: skip
    spending.sound()


def test_an_advance_larger_than_the_bill_keeps_the_rest(spending: Spending) -> None:
    spending.advance("2026-05-02", "10000", tds_rule="contract")
    bill = spending.bill("1", "2026-06-02", "4000", tds_rule="contract")
    assert (bill["tds"], bill["payable"], bill["unpaid"]) == ("0.00", "0.00", "0.00")
    assert spending.owed() == ("0.00", "0.00", "6000.00")
    spending.sound()


def test_the_tax_is_paid_to_the_government_once(spending: Spending) -> None:
    """Row "TDS deposited"."""
    spending.bill("1", "2026-05-02", "50000", tds_rule="contract")
    (tax,) = spending.read("/tds-to-pay")["items"]
    assert (tax["due_on"], tax["amount"]) == ("2026-06-07", "1000.00")
    payment = spending.asked("tax", withholding_ids=[tax["id"]])
    assert spending.read("/tds-to-pay")["items"] == []
    body = {
        "kind": "tax",
        "method": "bank_transfer",
        "purpose": "TDS",
        "money_account_id": spending.books.account("1020"),
        "withholding_ids": [tax["id"]],
    }
    refused(spending.send("accountant", "/vendor-payments", body), 409, "expenses.nothing_left")
    spending.paid(payment, "2026-06-05")
    assert spending.balances("2130", "1020") == [0, -1000]
    (row,) = spending.read(f"/tds-register?{SPAN}")["items"]
    assert (row["deposited_on"], row["challan"]) == ("2026-06-05", "UTR 1")
    # A bill whose tax is with the government stays.
    (bill,) = spending.read("/vendor-bills")["items"]
    path = f"/vendor-bills/{bill['id']}"
    spending.do("accountant", f"{path}/request-cancel", {"on": "2026-07-01", **WHY})
    refused(spending.send("treasurer", f"{path}/cancel"), 409, "expenses.tax_paid_already")
    # Until that payment is taken back.
    back = spending.take_back(f"/vendor-payments/{payment['id']}", "2026-07-01")
    assert back["status"] == "cancelled"
    assert len(spending.read("/tds-to-pay")["items"]) == 1
    spending.do("treasurer", f"{path}/cancel")
    assert spending.balances("2130", "1020", "2020", "5060") == [0, 0, 0, 0]
    assert spending.read(f"/tds-register?{SPAN}")["items"] == []
    spending.sound()


def test_the_limits_of_the_law_warn_and_do_not_refuse(spending: Spending) -> None:
    spending.vendor(tds_rule="contract")

    def warnings(number: str, amount: str, **more: Any) -> dict[str, str | None]:
        found = spending.preview(number, "2026-06-02", amount, **more)
        return {one["code"]: one["amount"] for one in found["warnings"]}

    assert warnings("1", "30000") == {}
    assert warnings("1", "30001") == {"tds_expected": "30001.00"}
    assert "tds_not_needed" in warnings("1", "5000", tds_rule="contract")
    for number in range(4):
        spending.bill(f"E/{number}", "2026-05-02", "25000")
    # Above 1,00,000 in the year, and nothing was kept back from the first four.
    assert warnings("5", "25000", tds_rule="contract") == {"tds_earlier": "100000.00"}
    caught = spending.bill("5", "2026-06-02", "25000", tds_rule="contract", tds_earlier="100000")
    assert caught["tds"] == "2500.00"
    assert warnings("6", "25000", tds_rule="contract") == {}


def test_without_a_pan_the_rate_is_higher(spending: Spending) -> None:
    body = {"name": "No Number", "tds_rule": "contract"}
    vendor = spending.do("accountant", "/vendors", body)["id"]
    found = spending.preview("1", "2026-06-02", "50000", vendor_id=vendor, tds_rule="contract")
    assert found["figures"]["tds"] == "10000.00"
    assert "no_pan" in {one["code"] for one in found["warnings"]}


def test_reverse_charge_is_owed_to_the_government(spending: Spending) -> None:
    """Row "Reverse-charge tax". The vendor asks only for the amount before tax."""
    lines = [
        {**spending.line("1000"), "gst_rate": "18"},
        {**spending.line("1000"), "gst_rate": "18", "claim_gst": True},
    ]
    spending.bill("1", "2026-05-02", "2000", lines=lines, reverse_charge=True)
    assert spending.owed()[0] == "2000.00"
    books = spending.books
    names = {one["name"]: one["code"] for one in books.accounts.values()}
    own = next(code for name, code in names.items() if "everse" in name)
    claimed = next(code for name, code in names.items() if name.startswith("GST input"))
    assert spending.balances("5060", own, claimed) == [2180, -360, 180]
    register = spending.read(f"/gst-purchases?{SPAN}")
    assert (register["taxable"], register["tax"], register["claimed"]) == (
        "2000.00", "360.00", "180.00",
    )  # fmt: skip
    row = register["items"][0]
    assert Decimal(row["central"]) == Decimal(row["state"]) > 0 == Decimal(row["integrated"])
    spending.sound()


# What a bill may say


def test_a_bill_is_entered_once(spending: Spending) -> None:
    first = spending.do("accountant", "/vendor-bills", spending.body("INV-7/A", "2026-05-02", "9"))
    same = spending.body("inv 7a", "2026-06-02", "9")
    refused(spending.send("accountant", "/vendor-bills", same), 409, "expenses.bill_entered_before")
    spending.do("accountant", f"/vendor-bills/{first['id']}/withdraw")
    ok(spending.send("accountant", "/vendor-bills", same))


def test_the_same_bill_at_the_same_moment(spending: Spending) -> None:
    body = spending.body("1", "2026-05-02", "9")
    with ThreadPoolExecutor(4) as threads:
        sent = list(
            threads.map(lambda _: spending.send("accountant", "/vendor-bills", body), range(4))
        )
    assert sorted(one.status_code for one in sent) == [201, 409, 409, 409]


def test_a_bill_has_to_add_up(spending: Spending) -> None:
    lines = [{**spending.line("99.55"), "gst_rate": "18"}]
    # 117.47, which the vendor rounded.
    found = spending.preview("1", "2026-05-02", "118", lines=lines)
    assert (found["problems"], found["figures"]["rounding"]) == ([], "0.53")
    assert problems(spending.preview("1", "2026-05-02", "119", lines=lines)) == {
        ("body.total", "does_not_add_up")
    }
    spending.bill("1", "2026-05-02", "118", lines=lines)
    assert spending.owed()[0] == "118.00"
    spending.sound()


def test_what_a_bill_may_not_say(spending: Spending) -> None:
    def found(**more: Any) -> set[tuple[str, str]]:
        return problems(spending.preview("1", "2026-05-02", "100", **more))

    assert found(invoice_date="2027-01-16") >= {("body.invoice_date", "in_future")}
    assert found(due_on="2026-05-01") == {("body.due_on", "before_start")}
    assert found(retention="5") == {("body.retention_due_on", "date_needed")}
    assert found(retention="101", retention_due_on="2026-06-01") == {("body.retention", "too_much")}
    for code in ("1020", "2020", "2130", "4010"):
        assert found(lines=[spending.line("100", code)]) & {
            ("body.lines.0.account_id", "not_for_bills")
        }, code
    draft = spending.do(
        "accountant", "/vendor-bills", spending.body("1", "2026-05-02", "90", total="100")
    )
    refused(
        spending.send("accountant", f"/vendor-bills/{draft['id']}/submit"), 422, "request.invalid"
    )


def test_a_draft_is_changed_and_a_posted_bill_is_not(spending: Spending) -> None:
    draft = spending.do("accountant", "/vendor-bills", spending.body("1", "2026-05-02", "90"))
    path = f"/vendor-bills/{draft['id']}"
    changed = {**spending.body("1", "2026-05-02", "95"), "version": draft["version"]}
    now = spending.do("accountant", path, changed, "PUT")
    assert now["total"] == "95.00"
    refused(spending.send("accountant", path, changed, "PUT"), 409, "resource.changed")
    spending.do("accountant", f"{path}/submit")
    sent_back = spending.do("treasurer", f"{path}/reject", WHY)
    assert (sent_back["status"], sent_back["decision_reason"]) == ("draft", WHY["reason"])
    spending.do("accountant", f"{path}/submit")
    posted = spending.do("treasurer", f"{path}/approve")
    changed["version"] = posted["version"]
    refused(spending.send("accountant", path, changed, "PUT"), 409, "expenses.not_in_this_state")
    with (
        pytest.raises(DBAPIError, match="never changes"),
        spending.town.app_db.society_transaction(
            context_for(spending.society), FakeAccess()
        ) as uow,
    ):
        uow.session.execute(
            text("UPDATE expenses.vendor_invoice SET total = 1 WHERE id = :id"),
            {"id": draft["id"]},
        )


def test_figures_that_changed_are_not_approved(spending: Spending) -> None:
    """An advance was paid after the bill was handed in, so less is owed than the treasurer saw."""
    bill = spending.hand_in("1", "2026-05-02", "1000")
    spending.advance("2026-05-03", "100")
    path = f"/vendor-bills/{bill['id']}"
    refused(spending.send("treasurer", f"{path}/approve"), 409, "expenses.figures_changed")
    spending.do("accountant", f"{path}/withdraw")
    assert spending.do("accountant", f"{path}/submit")["advance_used"] == "100.00"
    spending.do("treasurer", f"{path}/approve")
    assert spending.owed() == ("900.00", "0.00", "0.00")
    spending.sound()


def test_the_scanned_bill_is_kept_with_it(spending: Spending) -> None:
    accountant = spending.books.accountant
    base, headers = f"/api/v1/societies/{spending.society}", {}
    headers["Authorization"] = f"Bearer {accountant.token}"
    file = send_file(accountant.client, base, PDF, "lamps.pdf", headers=headers)
    body = spending.body("1", "2026-05-02", "90", file_id=file)
    bill = spending.do("accountant", "/vendor-bills", body)
    assert (bill["file_id"], bill["file_name"]) == (file, "lamps.pdf")
    # Any office that reads bills opens it.
    link = spending.do("treasurer", f"/vendor-bills/{bill['id']}/link")
    assert accountant.client.get(link["url"]).content == PDF
    other = spending.body("2", "2026-05-02", "90", file_id=file)
    refused(spending.send("accountant", "/vendor-bills", other), 409, "file.in_use")
    without = spending.do("accountant", "/vendor-bills", spending.body("2", "2026-05-02", "90"))
    refused(
        spending.send("treasurer", f"/vendor-bills/{without['id']}/link"), 404, "resource.not_found"
    )


# Funds


def test_a_repair_fund_is_spent_by_two_offices_and_a_decision(spending: Spending) -> None:
    """Row "Fund spent on a repair". It never touches the income and expenditure account."""
    lines = [spending.line("7000", None, REPAIR)]
    found = spending.preview("1", "2026-05-02", "7000", lines=lines)
    assert problems(found) == {("body.resolution", "resolution_needed")}
    bill = spending.hand_in(
        "1", "2026-05-02", "7000", lines=lines, resolution="general meeting, item 4"
    )
    assert bill["second_reasons"] == ["restricted_fund"]
    path = f"/vendor-bills/{bill['id']}"
    spending.do("treasurer", f"{path}/approve")
    spending.do("chairman", f"{path}/second")
    assert spending.balances("3040", "2020") == [7000, -7000]
    spending.settle("2026-05-10")
    (fund,) = [
        one
        for one in spending.read("/reports/funds?since=2026-04-01&until=2027-03-31")["rows"]
        if one["name"] == REPAIR
    ]
    assert (fund["used"], fund["in_bank"]) == ("7000.00", "-7000.00")
    spending.sound()


def test_a_bill_of_two_funds_is_owed_by_both(spending: Spending) -> None:
    lines = [spending.line("3000"), spending.line("1000", None, REPAIR)]
    bill = spending.hand_in(
        "1", "2026-05-02", "4000", lines=lines, resolution="meeting", tds_rule="contract"
    )
    spending.do("treasurer", f"/vendor-bills/{bill['id']}/approve")
    spending.do("chairman", f"/vendor-bills/{bill['id']}/second")
    owed = {one["fund"]: one["unpaid"] for one in spending.read("/payables")["items"]}
    assert owed == {"General": "2940.00", REPAIR: "980.00"}
    spending.settle("2026-05-10")
    assert spending.owed()[0] == "0.00"
    spending.sound()


# Paying


def test_bills_are_paid_in_parts(spending: Spending) -> None:
    """Row "Vendor paid"."""
    spending.bill("1", "2026-05-02", "1000", retention="100", retention_due_on="2026-08-01")
    spending.bill("2", "2026-05-03", "500")
    paid = spending.settle("2026-05-20", "400")
    assert (paid["status"], paid["number"]) == ("paid", "PV/2026-27/00001")
    assert spending.owed() == ("1000.00", "100.00", "0.00")
    assert spending.balances("1020") == [-400]
    items = spending.read("/payables")["items"]
    assert [(one["reference"] is not None, one["side"], one["unpaid"]) for one in items] == [
        (True, "payable", "500.00"), (True, "payable", "500.00"), (True, "retention", "100.00"),
    ]  # fmt: skip
    spending.settle("2026-08-02")
    assert spending.owed() == ("0.00", "0.00", "0.00")
    assert spending.balances("1020") == [-1500]
    spending.sound()


def test_nothing_is_paid_twice(spending: Spending) -> None:
    spending.bill("1", "2026-05-02", "1000")
    (item,) = spending.read("/payables")["items"]
    whole = [{"item_id": item["id"], "amount": "1000"}]
    first = spending.asked("bills", items=whole)
    assert spending.read("/payables")["items"][0]["free"] == "0.00"
    body = {
        "kind": "bills", "method": "cash", "purpose": "Lamps", "vendor_id": spending.vendor(),
        "money_account_id": spending.books.account("1010"), "items": whole,
    }  # fmt: skip
    refused(spending.send("accountant", "/vendor-payments", body), 409, "expenses.nothing_left")
    spending.do("treasurer", f"/vendor-payments/{first['id']}/reject", WHY)
    second = spending.asked("bills", items=whole)
    spending.do("treasurer", f"/vendor-payments/{second['id']}/approve")
    done = {"paid_on": "2026-05-09", "reference": "UTR 9"}
    path = f"/vendor-payments/{second['id']}/record-paid"
    with ThreadPoolExecutor(3) as threads:
        sent = list(threads.map(lambda _: spending.send("accountant", path, done), range(3)))
    assert sorted(one.status_code for one in sent) == [200, 409, 409]
    assert spending.balances("1020", "2020") == [-1000, 0]
    spending.sound()


def test_a_returned_transfer_is_owed_again(spending: Spending) -> None:
    spending.bill("1", "2026-05-02", "1000")
    paid = spending.settle("2026-05-20")
    path = f"/vendor-payments/{paid['id']}"
    spending.do("accountant", f"{path}/request-cancel", {"on": "2026-06-01", **WHY})
    refused(spending.send("accountant", f"{path}/cancel"), 403, "access.denied")
    spending.do("treasurer", f"{path}/refuse-cancel", WHY)
    assert spending.take_back(path, "2026-06-01")["status"] == "cancelled"
    assert spending.owed()[0] == "1000.00"
    # The report of that day still shows it as paid.
    assert spending.read("/vendor-ageing?as_of=2026-05-31")["totals"]["owed"] == "0.00"
    spending.settle("2026-06-02")
    spending.sound()


def test_a_bill_that_was_paid_is_not_cancelled(spending: Spending) -> None:
    bill = spending.bill("1", "2026-05-02", "1000")
    paid = spending.settle("2026-05-20", "10")
    path = f"/vendor-bills/{bill['id']}"
    spending.do("accountant", f"{path}/request-cancel", {"on": "2026-06-01", **WHY})
    refused(spending.send("treasurer", f"{path}/cancel"), 409, "expenses.settled_elsewhere")
    spending.take_back(f"/vendor-payments/{paid['id']}", "2026-06-01")
    assert spending.do("treasurer", f"{path}/cancel")["status"] == "cancelled"
    assert spending.balances("2020", "5060", "1020") == [0, 0, 0]
    # The number can be entered again.
    spending.bill("1", "2026-05-02", "900")
    spending.sound()


def test_a_cancelled_bill_gives_the_advance_back(spending: Spending) -> None:
    advance = spending.advance("2026-05-02", "300")
    bill = spending.bill("1", "2026-05-09", "1000")
    path = f"/vendor-payments/{advance['id']}"
    spending.do("accountant", f"{path}/request-cancel", {"on": "2026-06-01", **WHY})
    refused(spending.send("treasurer", f"{path}/cancel"), 409, "expenses.settled_elsewhere")
    spending.take_back(f"/vendor-bills/{bill['id']}", "2026-06-01")
    assert spending.owed() == ("0.00", "0.00", "300.00")
    spending.do("treasurer", f"{path}/cancel")
    assert spending.owed() == ("0.00", "0.00", "0.00")
    spending.sound()


def test_a_transfer_needs_its_number(spending: Spending) -> None:
    spending.bill("1", "2026-05-02", "10")
    items = [{"item_id": one["id"], "amount": "10"} for one in spending.read("/payables")["items"]]
    payment = spending.asked("bills", items=items)
    path = f"/vendor-payments/{payment['id']}"
    spending.do("treasurer", f"{path}/approve")
    sent = spending.send("accountant", f"{path}/record-paid", {"paid_on": "2026-05-03"})
    assert errors(sent) == {("body.reference", "reference_needed")}
    late = {"paid_on": "2027-02-03", "reference": "1"}
    assert errors(spending.send("accountant", f"{path}/record-paid", late)) == {
        ("body.paid_on", "in_future")
    }


# Credit notes


def test_a_credit_note_lowers_the_bill_and_then_gives_an_advance(spending: Spending) -> None:
    """Row "Vendor credit note"."""
    bill = spending.bill("1", "2026-05-02", "1000")
    spending.settle("2026-05-10", "700")
    note = spending.bill("CN/1", "2026-05-20", "400", against_id=bill["id"])
    assert (note["kind"], note["number"]) == ("credit_note", "VC/2026-27/00001")
    assert spending.owed() == ("0.00", "0.00", "100.00")
    assert spending.balances("5060", "1130") == [600, 100]
    more = spending.preview("CN/2", "2026-05-20", "601", against_id=bill["id"])
    assert problems(more) == {("body.total", "more_than_bill")}
    assert spending.bill("2", "2026-06-02", "150")["payable"] == "50.00"
    spending.sound()


# Reports


def test_the_ageing_goes_by_the_due_date(spending: Spending) -> None:
    for number, due in enumerate(
        ("2026-09-01", "2026-08-15", "2026-07-15", "2026-06-10", "2026-05-02")
    ):
        spending.bill(str(number), "2026-05-02", str(10 ** (number + 1)), due_on=due)
    ageing = spending.read("/vendor-ageing?as_of=2026-09-01")
    assert ageing["rows"][0]["amounts"] == ["10.00", "100.00", "1000.00", "10000.00", "100000.00"]
    assert ageing["totals"]["owed"] == ageing["owed_in_books"] == "111110.00"
    waits = spending.read("/expenses-waiting")
    assert (waits["owed"], waits["overdue"]) == ("111110.00", "111110.00")
    spending.sound()


def test_an_opening_balance_brings_the_vendors(town: Town) -> None:
    books = keep_books(town, months=10)
    spending = Spending(town, books)
    party = spending.do("accountant", "/vendors", {"name": "Old Guards", "pan": PAN})["party_id"]
    of = ("party", party)
    lines: list[LineOf] = [
        ("1020", 5000),
        ("2020", -3000, "General", of),
        ("1130", 500, "General", of),
        ("3900", -2500),
    ]
    body = {"version": 0, "lines": [books.line(*one) for one in lines], "dues": [], "advances": []}
    wrong = {**body, "lines": [books.line("2020", 5, "General", of), books.line("3900", -5)]}
    state = spending.do("accountant", "/opening-balance", wrong, "PUT")["opening"]
    assert "other_side" in {code for _, code in problems(state)}
    body["version"] = state["version"]
    spending.do("accountant", "/opening-balance", body, "PUT")
    spending.do("accountant", "/opening-balance/submit")
    spending.do("treasurer", "/opening-balance/post")
    spending.vendors["Bright Lights"] = spending.read("/vendors")["items"][0]["id"]
    assert spending.owed() == ("3000.00", "0.00", "500.00")
    spending.settle("2026-04-20")
    assert spending.owed() == ("0.00", "0.00", "500.00")
    spending.sound()


def test_a_voucher_cannot_touch_what_vendors_are_owed(spending: Spending) -> None:
    party = spending.read(f"/vendors/{spending.vendor()}")["party_id"]
    body = spending.books.body(
        "2026-05-02", ("5060", 10), ("2020", -10, "General", ("party", party))
    )
    voucher = spending.do("accountant", "/vouchers", body)
    sent = spending.send("accountant", f"/vouchers/{voucher['id']}/submit")
    assert "from_expenses_only" in {code for _, code in errors(sent)}
    # Nor one that was handed in before this rule was there.
    with spending.town.app_db.society_transaction(
        context_for(spending.society), FakeAccess()
    ) as uow:
        uow.session.execute(
            update(Voucher)
            .where(Voucher.id == uuid.UUID(voucher["id"]))
            .values(status="submitted", submitted_by=spending.books.accountant.user_id,
                    submitted_at=spending.town.clock.now())
        )  # fmt: skip
    assert not spending.books.approve(voucher["id"]).is_success


# Vendors


def test_the_whole_account_number_is_for_whoever_pays(spending: Spending) -> None:
    vendor = spending.vendor()
    path = f"/vendors/{vendor}/bank-details"
    body = {"holder": "Bright Lights", "account": "0001 2345 6789", "ifsc": "exmp0000001"}
    assert errors(spending.send("accountant", path, {**body, "ifsc": "EXMP1"})) == {
        ("body.ifsc", "not_an_ifsc")
    }
    found = spending.do("accountant", path, body)
    assert found["approved"] is None
    bank = f"/vendor-bank-details/{found['proposed']['id']}"
    how = {"how": "Called the number that we had"}
    refused(spending.send("accountant", f"{bank}/approve", how), 403, "access.denied")
    approved = spending.do("treasurer", f"{bank}/approve", how)["approved"]
    assert (approved["account"], approved["confirmed_how"]) == ("000123456789", how["how"])
    seen = spending.books.read(path, spending.books.chairman)["approved"]
    assert seen["account"] == "••••6789"
    # Stored so that only the program can read it.
    with spending.town.app_db.society_transaction(
        context_for(spending.society), FakeAccess()
    ) as uow:
        stored = uow.session.execute(
            text("SELECT account_encrypted FROM expenses.vendor_bank")
        ).scalar_one()
        assert "6789" not in stored


def test_a_vendor_is_known_by_the_right_numbers(spending: Spending) -> None:
    def add(**more: Any) -> Response:
        return spending.send("accountant", "/vendors", {"name": "Other", **more})

    assert errors(add(pan="12345")) == {("body.pan", "not_a_pan")}
    assert errors(add(gstin="27AAAFB1234C1Z")) == {("body.gstin", "not_a_gstin")}
    gstin = "27AAAFB1234C1Z5"
    assert errors(add(gstin=gstin, pan="AAAFB9999C")) == {("body.pan", "other_pan")}
    vendor = ok(add(gstin=gstin)).json()
    assert vendor["pan_end"] == "234C"
    again = {"party_id": vendor["party_id"]}
    refused(spending.send("accountant", "/vendors", again), 409, "expenses.already_vendor")
    changed = spending.do(
        "accountant", f"/vendors/{vendor['id']}", {"version": vendor["version"], "active": False},
        "PUT",
    )  # fmt: skip
    # The number stays, although the form shows only its end.
    assert (changed["pan_end"], changed["active"]) == ("234C", False)
    found = spending.preview("1", "2026-05-02", "10", vendor_id=vendor["id"])
    assert ("body.vendor_id", "not_active") in problems(found)


def test_a_manager_enters_bills_and_sees_no_payments(spending: Spending) -> None:
    manager = spending.town.person(MEENA, spending.society, "facility_manager")
    bill = spending.do(manager, "/vendor-bills", spending.body("1", "2026-05-02", "10"))
    spending.do(manager, f"/vendor-bills/{bill['id']}/submit")
    refused(spending.send(manager, "/vendor-payments", method="GET"), 403, "access.denied")
    waits = spending.do(manager, "/expenses-waiting", method="GET")
    assert waits["bills"] == 1


# Budget


def test_a_budget_is_compared_with_the_books(spending: Spending) -> None:
    books = spending.books
    year = books.read("/financial-years")["items"][0]["id"]
    line = {"fund_id": books.fund("General"), "amount": "1000"}
    body = {
        "year_id": year, "version": 0, "decision": "general meeting",
        "lines": [{**line, "account_id": books.account("5060")}],
    }  # fmt: skip
    draft = spending.do("accountant", "/budget", body, "PUT")
    path = f"/budgets/{draft['id']}"
    refused(spending.send("treasurer", f"{path}/approve"), 409, "expenses.not_in_this_state")
    spending.do("accountant", f"{path}/submit")
    refused(spending.send("accountant", f"{path}/approve"), 403, "access.denied")
    assert spending.do("treasurer", f"{path}/approve")["status"] == "approved"
    spending.bill("1", "2026-05-02", "600")
    spending.hand_in("2", "2026-05-02", "300")
    # What no bill caused counts too, and what a budget did not plan is shown.
    books.enter("2026-05-03", ("5060", 50), ("5130", 5), ("1010", -55))
    rows = {one["code"]: one for one in spending.read(f"/budget?year_id={year}")["rows"]}
    assert [rows["5060"][name] for name in ("planned", "actual", "waiting", "left")] == [
        "1000.00", "650.00", "300.00", "50.00",
    ]  # fmt: skip
    assert rows["5130"]["planned"] == "0.00"
    over = spending.preview("3", "2026-05-02", "51")
    assert [(one["code"], one["amount"]) for one in over["warnings"]] == [("over_budget", "1.00")]
    assert over["second_reasons"] == []
    spending.rules(over_budget="second")
    over = spending.preview("3", "2026-05-02", "51")
    assert over["second_reasons"] == ["over_budget"]
    # The next one replaces it.
    more = {**body, "lines": [{**body["lines"][0], "amount": "2000"}]}
    path = f"/budgets/{spending.do('accountant', '/budget', more, 'PUT')['id']}"
    spending.do("accountant", f"{path}/submit")
    spending.do("treasurer", f"{path}/approve")
    assert spending.preview("3", "2026-05-02", "51")["warnings"] == []


# Rules without a database


def test_figures() -> None:
    fund, other, account = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    lines = [
        BillLine(account, fund, Decimal(100), Decimal(18)),
        BillLine(account, other, Decimal(50)),
    ]
    found = work_out(lines, Decimal(168), withheld=Withheld(Decimal(10)), retention=Decimal(8))
    assert [found.taxable, found.gst, found.tds, found.payable] == [150, 18, 15, 145]
    parts = by_fund(lines, found, reverse_charge=False)
    assert sum(one.payable for one in parts.values()) == 145
    assert part_of(Decimal(1), [Decimal(1)] * 3) == [
        Decimal("0.33"), Decimal("0.33"), Decimal("0.34"),
    ]  # fmt: skip
    assert take(Decimal(5), [Decimal(3), Decimal(4)]) == [3, 2]
    # A taxed advance that covers all of it leaves no tax.
    whole = work_out(
        lines, Decimal(168), withheld=Withheld(Decimal(10)), advances=[(Decimal(500), True)]
    )
    assert [whole.tds, whole.advance_used, whole.payable] == [0, 168, 0]
    # One without tax leaves room for the tax.
    untaxed = work_out(
        lines, Decimal(168), withheld=Withheld(Decimal(10)), advances=[(Decimal(500), False)]
    )
    assert [untaxed.tds, untaxed.advance_used, untaxed.payable] == [15, 153, 0]


def test_days_and_rates_of_tax() -> None:
    assert deposit_due(date(2026, 4, 30)) == date(2026, 5, 7)
    assert deposit_due(date(2026, 12, 1)) == date(2027, 1, 7)
    assert deposit_due(date(2027, 3, 2)) == date(2027, 4, 30)
    assert (fiscal_year(date(2027, 3, 31)), fiscal_year(date(2027, 4, 1))) == (2026, 2027)
    assert rules_on(date(2026, 3, 31)) == {}
    later = Rule("contract", "n", "s", Decimal(3), Decimal(3), None, None, date(2027, 10, 1))
    rules = (*RULES, later)
    assert rules_on(date(2027, 9, 30), rules)["contract"].others == 2
    assert rules_on(date(2027, 10, 1), rules)["contract"].others == 3
    assert RULES[0].rate(individual=True, has_pan=True) == 1
    assert RULES[0].rate(individual=True, has_pan=False) == 20


def test_numbers_of_vendors() -> None:
    assert is_pan(PAN)
    assert not is_pan("AAAFB1234")
    assert pan_of_gstin("27AAAFB1234C1Z5") == PAN
    assert pan_of_gstin("27AAAFB1234C") is None
    assert is_ifsc("EXMP0000001")
    assert not is_ifsc("EXMP1000001")
    assert number_key("Inv-7/a") == number_key("INV 7A")
