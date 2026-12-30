"""Vendors, bills and payments of the local society, with some work left for every office. All of
them are invented. This runs after the books are written, because a month has to be open."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

from app.modules.accounting.application.common import years_of
from app.modules.accounting.public import Books
from app.modules.expenses.application.bills import (
    BillDetails,
    LineInput,
    approve_bill,
    save_bill,
    submit_bill,
)
from app.modules.expenses.application.budgets import (
    BudgetLine,
    decide_budget,
    save_budget,
    submit_budget,
)
from app.modules.expenses.application.payments import (
    PaymentDetails,
    approve_payment,
    list_payables,
    prepare_payment,
    record_paid,
)
from app.modules.expenses.application.policy import (
    Rules,
    decide_policy,
    propose_policy,
    read_policy,
)
from app.modules.expenses.application.vendors import (
    VendorDetails,
    add_vendor,
    decide_bank,
    propose_bank,
)
from devtools.example_year import REPAIR, ExampleBooks, G

LIFT, CLEANING, PLUMBER = "Sunrise Lift Services", "Spotless Housekeeping", "Ramesh Patil"
PAINTER, AUDITOR, CLAIMANT = "Rainbow Painters", "Rao and Associates", "Indira Rao, expenses"
MEETING = "General meeting of 28 March 2026"

# Account, fund, and the plan for the year.
PLAN = (
    ("4010", G, "624000"),
    ("4020", G, "84000"),
    ("5010", G, "360000"),
    ("5020", G, "96000"),
    ("5030", G, "165000"),
    ("5040", G, "60000"),
    ("5050", G, "60000"),
    ("5060", G, "15000"),
    ("5120", G, "20000"),
    (None, REPAIR, "80000"),
)


class ExampleExpenses:
    def __init__(self, example: ExampleBooks, today: date) -> None:
        self._example = example
        self._clock = example.clock
        self._today = today
        self._vendors: dict[str, uuid.UUID] = {}

    def write(self) -> None:
        self._rules()
        self._budget()
        self._register()
        self._history()
        self._work_to_do()

    def _day(self, ago: int) -> date:
        """In a month that is surely open."""
        return max(self._today - timedelta(days=ago), date(2026, 4, 1))

    def _rules(self) -> None:
        with self._example.as_("accountant") as uow:
            propose_policy(uow, self._clock, Rules(Decimal(50_000), Decimal(500)), MEETING)
        with self._example.as_("chairman") as uow:
            proposed = read_policy(uow).proposed
            assert proposed is not None  # noqa: S101
            decide_policy(uow, self._clock, proposed.id, approve=True, reason=None)

    def _budget(self) -> None:
        with self._example.as_("accountant") as uow:
            books = Books(uow)
            lines = [
                BudgetLine(
                    _account(books, code) if code else None, _fund(books, fund), Decimal(amount)
                )
                for code, fund, amount in PLAN
            ]
            year = years_of(uow)[-1].id
            budget = save_budget(uow, self._clock, year, lines, MEETING, 0).id
            submit_budget(uow, self._clock, budget)
        with self._example.as_("treasurer") as uow:
            decide_budget(uow, self._clock, budget, approve=True, reason=None)

    def _register(self) -> None:
        known = (
            (LIFT, VendorDetails("business", False, "27AAAFS0002Z1Z5", None, "contract", 15)),
            (CLEANING, VendorDetails("business", False, None, "AAAFS0003Z", "contract", 10)),
            (PLUMBER, VendorDetails("business", True, None, None, None, 7)),
            (PAINTER, VendorDetails("business", True, None, "AAAPR0004Z", "contract", 15)),
            (AUDITOR, VendorDetails("business", False, None, "AAAFR0005Z", "professional", 30)),
            (CLAIMANT, VendorDetails("claimant", True, None, None, None, 0)),
        )
        with self._example.as_("accountant") as uow:
            for name, details in known:
                found = add_vendor(uow, self._clock, self._example.vault, name, details)
                self._vendors[name] = found.vendor.id
        for name, account in ((LIFT, "000111222333"), (CLEANING, "000444555666")):
            with self._example.as_("accountant") as uow:
                bank = propose_bank(
                    uow, self._clock, self._example.vault,
                    self._vendors[name], name, account, "EXMP0000001",
                ).id  # fmt: skip
            if name == LIFT:
                with self._example.as_("treasurer") as uow:
                    how = "Called the number on last year's contract"
                    decide_bank(uow, self._clock, bank, approve=True, how=how)

    def _history(self) -> None:
        lift = self._bill(
            LIFT, "SLS/118", 50, "Lift maintenance for three months", "5050", "12000", "14160",
            gst="18", rule="contract",
        )  # fmt: skip
        self._approve(lift)
        self._paid(LIFT, 38, "Lift maintenance, SLS/118")
        self._approve(
            self._bill(CLEANING, "42", 45, "Deep cleaning of the tanks", "5020", "6500", "6500")
        )
        self._approve(
            self._bill(PLUMBER, "7", 20, "Leaking pipe in wing A", "5060", "1800", "1800")
        )
        with self._example.as_("accountant") as uow:
            books = Books(uow)
            advance = prepare_payment(
                uow,
                self._clock,
                PaymentDetails(
                    "advance",
                    "bank_transfer",
                    _account(books, "1020"),
                    "Advance for painting the stairs",
                    self._vendors[PAINTER],
                    fund_id=books.general.id,
                    amount=Decimal(20_000),
                    tds_rule="contract",
                ),
            ).id
        with self._example.as_("treasurer") as uow:
            approve_payment(uow, self._clock, advance)
        with self._example.as_("accountant") as uow:
            record_paid(uow, self._clock, advance, self._day(12), "UTR PAINT 01")

    def _work_to_do(self) -> None:
        """For the treasurer a bill and a payment, for the chairman a bill, and a draft."""
        self._bill(
            LIFT, "SLS/163", 4, "New door sensor", "5060", "8400", "9912", gst="18",
            rule="contract",
        )  # fmt: skip
        roof = self._bill(
            PLUMBER, "9", 6, "Terrace waterproofing, wing B", None, "24000", "24000", fund=REPAIR,
            resolution="General meeting of 27 September 2026, item 6",
        )  # fmt: skip
        self._approve(roof)
        self._bill(AUDITOR, "RA/77", 2, "Half-yearly audit", "5120", "9000", "9000", hand_in=False)
        self._bill(CLAIMANT, "1", 1, "Tea for the general meeting", "5130", "640", "640")
        self._pay(CLEANING, "Cleaning of the tanks, bill 42")

    def _bill(
        self,
        vendor: str,
        number: str,
        ago: int,
        what: str,
        account: str | None,
        amount: str,
        total: str,
        *,
        gst: str = "0",
        rule: str | None = None,
        fund: str = G,
        resolution: str | None = None,
        hand_in: bool = True,
    ) -> uuid.UUID:
        with self._example.as_("accountant") as uow:
            books = Books(uow)
            line = LineInput(
                _account(books, account) if account else None,
                _fund(books, fund),
                Decimal(amount),
                Decimal(gst),
            )
            details = BillDetails(
                self._vendors[vendor], number, self._day(ago), what, [line], Decimal(total),
                tds_rule=rule, resolution=resolution,
            )  # fmt: skip
            bill = save_bill(uow, self._clock, details).id
            if hand_in:
                submit_bill(uow, self._clock, bill)
            return bill

    def _approve(self, bill: uuid.UUID) -> None:
        with self._example.as_("treasurer") as uow:
            approve_bill(uow, self._clock, bill)

    def _pay(self, vendor: str, purpose: str) -> uuid.UUID:
        """All that this vendor is owed."""
        with self._example.as_("accountant") as uow:
            vendor_id = self._vendors[vendor]
            items = {one.left.item.id: one.free for one in list_payables(uow, vendor_id)}
            details = PaymentDetails(
                "bills", "bank_transfer", _account(Books(uow), "1020"), purpose, vendor_id, items
            )
            return prepare_payment(uow, self._clock, details).id

    def _paid(self, vendor: str, ago: int, purpose: str) -> None:
        payment = self._pay(vendor, purpose)
        with self._example.as_("treasurer") as uow:
            approve_payment(uow, self._clock, payment)
        with self._example.as_("accountant") as uow:
            record_paid(uow, self._clock, payment, self._day(ago), f"UTR {vendor[:3].upper()} 01")


def _account(books: Books, code: str) -> uuid.UUID:
    return next(row.id for row in books.accounts.values() if row.code == code)


def _fund(books: Books, name: str) -> uuid.UUID:
    return next(row.id for row in books.funds.values() if row.name == name)
