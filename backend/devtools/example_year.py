"""One invented society's books for 2026-27, as the ledger of a small co-operative could look.

The local stack shows it, and `tests/test_example_year.py` compares the statements with figures that
were added up by hand. No accountant has checked them yet: TESTING_STRATEGY asks for that.
"""

import uuid
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import Range

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.modules.accounting.application.books import (
    InvestmentDetails,
    add_next_year,
    save_investment,
    start_books,
)
from app.modules.accounting.application.common import Books, periods_of, years_of
from app.modules.accounting.application.periods import (
    ask_to_close,
    decide_request,
    open_period,
)
from app.modules.accounting.application.vouchers import (
    VoucherDetails,
    post_voucher,
    prepare_reversal,
    save_voucher,
    submit_voucher,
)
from app.modules.accounting.domain.charts import ChartKey
from app.modules.accounting.domain.ledger import EntryType, Line, SubLedger, SubLedgerKind
from app.modules.accounting.infrastructure.tables import Investment
from app.modules.billing.application.opening import (
    AdvancePaid,
    Due,
    OpeningDetails,
    post_opening,
    save_opening,
    submit_opening,
)
from app.modules.billing.public import open_items_agree
from app.modules.expenses.application.bills import (
    BillDetails,
    LineInput,
    approve_bill,
    save_bill,
    submit_bill,
)
from app.modules.expenses.application.payments import (
    PaymentDetails,
    approve_payment,
    list_payables,
    prepare_payment,
    record_paid,
)
from app.modules.expenses.application.registers import tds_register
from app.modules.expenses.application.vendors import VendorDetails, change_vendor, list_vendors
from app.modules.expenses.public import bring_vendors, vendor_items_agree
from app.modules.identity.public import ContactVault
from app.modules.people.infrastructure.tables import Party
from app.modules.property.infrastructure.tables import OwnershipShare, OwnershipTenure
from app.modules.society.application.units import NewUnit, insert_units
from app.modules.society.infrastructure.tables import Unit
from app.shared.labels import sort_key

G, SINKING, REPAIR, RESERVE = (
    "General",
    "Sinking fund",
    "Repair and maintenance fund",
    "Reserve fund",
)
GUARDS, OLD_DEPOSIT, NEW_DEPOSIT = "Eagle Eye Guards", "FD-2201", "FD-2318"
OPENS = date(2026, 4, 1)
COLLECTED = "Collected from members"

FLATS = {
    "A-101": "Farah Khan",
    "A-102": "Gopal Iyer",
    "A-201": "Harpreet Singh",
    "A-202": "Indira Rao",
    "B-101": "Joseph Dsouza",
    "B-102": "Kavita Joshi",
    "B-201": "Lalit Mehta",
    "B-202": "Meera Nair",
}

# Account code, fund, debit (or credit, below zero), and the party or deposit if there is one.
Side = tuple[str, str, str] | tuple[str, str, str, str]

OPENING: Sequence[Side] = (
    ("1010", G, "5000"),
    ("1020", G, "250000"),
    ("1020", SINKING, "180000"),
    ("1020", REPAIR, "60000"),
    ("1020", RESERVE, "100000"),
    ("1110", G, "32500"),
    ("1110", SINKING, "4000"),
    ("1210", SINKING, "500000", OLD_DEPOSIT),
    ("1320", G, "40000"),
    ("2010", G, "-3000"),
    ("2020", G, "-18000", GUARDS),
    ("3010", G, "-25000"),
    ("3020", RESERVE, "-100000"),
    ("3030", SINKING, "-684000"),
    ("3040", REPAIR, "-60000"),
    ("3900", G, "-281500"),
)
# Flat, due date, old bill, fund, principal, interest.
DUES = (
    ("A-101", date(2026, 3, 10), "MAR/0101", G, "5200", "0"),
    ("A-201", date(2025, 12, 10), "DEC/0201", G, "7400", "850"),
    ("A-201", date(2026, 3, 10), "MAR/0201", G, "7400", "0"),
    ("A-201", date(2026, 3, 10), "MAR/0201", SINKING, "1500", "0"),
    ("B-102", date(2025, 6, 10), "JUN/1102", G, "10000", "1650"),
    ("B-102", date(2025, 6, 10), "JUN/1102", SINKING, "2500", "0"),
)
ADVANCES = (("B-201", "RCPT/0412", G, "3000"),)


@dataclass(frozen=True)
class Written:
    on: date
    narration: str
    sides: Sequence[Side]
    reference: str | None = None
    entry_type: EntryType = EntryType.ORDINARY
    # Reversed on this day, because it was wrong.
    taken_back: date | None = None


def _months() -> list[date]:
    return [date(2026 + (month > 12), (month - 1) % 12 + 1, 1) for month in range(4, 16)]


def written() -> list[Written]:
    """Every voucher of the year, in the order of its date."""
    found = [
        Written(
            date(2026, 4, 5),
            "Security guards, March bill",
            (("2020", G, "18000", GUARDS), ("1020", G, "-18000")),
        ),
        Written(
            date(2026, 5, 2),
            "Cash drawn for the office",
            (("1010", G, "10000"), ("1020", G, "-10000")),
        ),
        Written(
            date(2026, 6, 1),
            "New fixed deposit",
            (("1210", SINKING, "150000", NEW_DEPOSIT), ("1020", SINKING, "-150000")),
        ),
        Written(
            date(2026, 7, 15),
            "Insurance of the buildings",
            (("5070", G, "36000"), ("1020", G, "-36000")),
            "POL-7781",
        ),
        Written(
            date(2026, 8, 20),
            "Gate motor repaired",
            (("5060", G, "12500"), ("1020", G, "-12500")),
            taken_back=date(2026, 8, 25),
        ),
        Written(
            date(2026, 8, 25),
            "Gate motor repaired, correct amount",
            (("5060", G, "1250"), ("1020", G, "-1250")),
        ),
        Written(
            date(2026, 9, 15),
            "Stationery and postage",
            (("5130", G, "6450.75"), ("1010", G, "-6450.75")),
        ),
        Written(
            date(2026, 9, 30),
            "Part of the surplus set aside",
            (("3900", G, "20000"), ("3020", RESERVE, "-20000")),
            "General meeting of 27 September 2026, item 4",
            EntryType.APPROPRIATION,
        ),
        Written(
            date(2026, 9, 30),
            "Interest on fixed deposit",
            (("1020", SINKING, "17500"), ("3030", SINKING, "-17500")),
            OLD_DEPOSIT,
        ),
        Written(
            date(2026, 11, 12),
            "Roof of wing B repaired, paid from the general account",
            (("3040", REPAIR, "75000"), ("1020", G, "-75000")),
            "INV-118",
        ),
        Written(
            date(2026, 12, 1),
            "Part of the roof repair settled between the funds",
            (("1020", G, "50000"), ("1020", REPAIR, "-50000")),
        ),
        Written(
            date(2026, 12, 31),
            "Bank interest",
            (("1020", G, "4320.25"), ("4120", G, "-4320.25")),
        ),
        Written(
            date(2027, 2, 9),
            "Bank transfer without a name",
            (("1020", G, "3000"), ("2060", G, "-3000")),
        ),
        Written(
            date(2027, 3, 31),
            "Depreciation of furniture",
            (("5230", G, "4000"), ("1320", G, "-4000")),
            entry_type=EntryType.AUDIT_ADJUSTMENT,
        ),
        Written(
            date(2027, 3, 31),
            "Fee of the auditor",
            (("5120", G, "15000"), ("2070", G, "-15000")),
            entry_type=EntryType.AUDIT_ADJUSTMENT,
        ),
    ]
    for first in _months():
        name = f"{first:%B %Y}"
        found += [
            Written(
                first.replace(day=10),
                f"{COLLECTED}, {name}",
                (
                    ("1020", G, "64000"),
                    ("1020", SINKING, "6000"),
                    ("1020", REPAIR, "4000"),
                    ("4010", G, "-52000"),
                    ("4020", G, "-7000"),
                    ("4030", G, "-5000"),
                    ("3030", SINKING, "-6000"),
                    ("3040", REPAIR, "-4000"),
                ),
            ),
            Written(
                first.replace(day=12),
                f"Electricity, {name}",
                (("5030", G, "14250.50"), ("1020", G, "-14250.50")),
            ),
            Written(
                first.replace(day=15),
                f"Housekeeping, {name}",
                (("5020", G, "8000"), ("1020", G, "-8000")),
            ),
            Written(
                first.replace(day=25),
                f"Security guards, {name}, less tax",
                (
                    ("5010", G, "30000"),
                    ("2130", G, "-600"),
                    ("2020", G, "-29400", GUARDS),
                ),
            ),
            Written(
                first.replace(day=28),
                f"Security guards paid, {name}",
                (("2020", G, "29400", GUARDS), ("1020", G, "-29400")),
            ),
        ]
        if first.month in (6, 9, 12, 3):
            found.append(
                Written(
                    first.replace(day=20),
                    "Water for three months",
                    (("5040", G, "15000"), ("1020", G, "-15000")),
                )
            )
        if first.month in (7, 10, 1):
            found.append(
                Written(
                    first.replace(day=7),
                    "Tax deducted from the guards, paid to the government",
                    (("2130", G, "1800"), ("1020", G, "-1800")),
                )
            )
    return sorted(found, key=lambda one: (one.entry_type == EntryType.AUDIT_ADJUSTMENT, one.on))


As = Callable[[str], AbstractContextManager[SocietyUnitOfWork]]


@dataclass
class ExampleBooks:
    """Acts through the use cases. `as_("accountant")` and `as_("treasurer")` give the people."""

    as_: As
    clock: Clock
    vault: ContactVault

    def start(self) -> None:
        with self.as_("accountant") as uow:
            add_register(uow, self.clock)
            start_books(uow, self.clock, ChartKey.COOPERATIVE, OPENS)
            open_period(uow, self.clock, self.period(uow, 1))
            for reference, principal, starts in (
                (OLD_DEPOSIT, "500000", date(2025, 9, 30)),
                (NEW_DEPOSIT, "150000", date(2026, 6, 1)),
            ):
                save_investment(
                    uow,
                    self.clock,
                    InvestmentDetails(
                        fund_id=_fund(Books(uow), SINKING),
                        bank="Invented Bank",
                        reference=reference,
                        principal=Decimal(principal),
                        rate=Decimal("7.0"),
                        starts_on=starts,
                        matures_on=starts.replace(year=starts.year + 3),
                        interest="paid_out",
                    ),
                )

    def bring_old_balances(self) -> None:
        with self.as_("accountant") as uow:
            details = OpeningDetails(
                lines_of(uow, OPENING),
                [
                    Due(flat, on, bill, fund, Decimal(owed), Decimal(interest), Decimal(0))
                    for flat, on, bill, fund, owed, interest in DUES
                ],
                [
                    AdvancePaid(flat, bill, fund, Decimal(paid))
                    for flat, bill, fund, paid in ADVANCES
                ],
                interest_known=True,
            )
            save_opening(uow, self.clock, details, 0)
            submit_opening(uow, self.clock)
        with self.as_("treasurer") as uow:
            post_opening(uow, self.clock, (bring_vendors,))
        with self.as_("accountant") as uow:
            (guards,) = list_vendors(uow)
            # An invented number. Without one, much more tax would have to be kept back.
            about = VendorDetails("business", False, None, "AAAFE0001Z", "contract", 15)
            change_vendor(
                uow,
                self.clock,
                self.vault,
                guards.vendor.id,
                guards.vendor.version,
                about,
                keep_pan=False,
            )

    def write(self, until: date, *, billed_from: date | None = None) -> None:
        """Every voucher dated up to this day. Months open as they are needed. From a month that
        is billed, what members pay comes from the bills instead of a voucher for all of them."""
        for one in written():
            if one.on > until or one.entry_type == EntryType.AUDIT_ADJUSTMENT:
                continue
            if billed_from and one.on >= billed_from and one.narration.startswith(COLLECTED):
                continue
            self.open_month_of(one.on)
            self.enter(one)

    def enter(self, one: Written) -> uuid.UUID:
        used = {side[0]: Decimal(side[2]) for side in one.sides}
        # What concerns a vendor is not written as a voucher.
        if "2020" in used and "5010" in used:
            return self.bill_of_guards(one, used["5010"])
        if "2020" in used or "2130" in used:
            return self.pay(one, "bills" if "2020" in used else "tax")
        voucher = self.prepare(one)
        entry = self.approve(voucher)
        if one.taken_back:
            with self.as_("accountant") as uow:
                back = prepare_reversal(
                    uow, self.clock, entry, one.taken_back, "The bill says 1,250, not 12,500"
                ).id
            self.approve(back)
        return entry

    def bill_of_guards(self, one: Written, amount: Decimal) -> uuid.UUID:
        with self.as_("accountant") as uow:
            books = Books(uow)
            account = next(row.id for row in books.accounts.values() if row.code == "5010")
            details = BillDetails(
                self.guards(uow),
                f"EEG/{one.on:%y%m}",
                one.on,
                one.narration,
                [LineInput(account, books.general.id, amount)],
                amount,
                tds_rule="contract",
            )
            bill = save_bill(uow, self.clock, details).id
            submit_bill(uow, self.clock, bill)
        with self.as_("treasurer") as uow:
            entry = approve_bill(uow, self.clock, bill).entry_id
            assert entry is not None  # noqa: S101
            return entry

    def pay(self, one: Written, kind: str) -> uuid.UUID:
        """All that the guards are owed, or all the tax that was kept back until then."""
        with self.as_("accountant") as uow:
            bank = next(row.id for row in Books(uow).accounts.values() if row.code == "1020")
            details = PaymentDetails(kind, "bank_transfer", bank, one.narration)
            if kind == "bills":
                guards = self.guards(uow)
                items = {row.left.item.id: row.free for row in list_payables(uow, guards)}
                details = replace(details, vendor_id=guards, items=items)
            else:
                taxes = tuple(row.tax.id for row in tds_register(uow, end=one.on, unpaid=True))
                details = replace(details, withholding_ids=taxes)
            payment = prepare_payment(uow, self.clock, details).id
        with self.as_("treasurer") as uow:
            approve_payment(uow, self.clock, payment)
        with self.as_("accountant") as uow:
            reference = f"UTR{one.on:%y%m%d}"
            entry = record_paid(uow, self.clock, payment, one.on, reference).entry_id
            assert entry is not None  # noqa: S101
            return entry

    @staticmethod
    def guards(uow: SocietyUnitOfWork) -> uuid.UUID:
        return next(one.vendor.id for one in list_vendors(uow) if one.name == GUARDS)

    def prepare(self, one: Written) -> uuid.UUID:
        with self.as_("accountant") as uow:
            details = VoucherDetails(
                one.entry_type, one.on, one.narration, one.reference, None, lines_of(uow, one.sides)
            )
            voucher = save_voucher(uow, self.clock, details)
            return submit_voucher(uow, self.clock, voucher.id).id

    def approve(self, voucher: uuid.UUID) -> uuid.UUID:
        with self.as_("treasurer") as uow:
            entry = post_voucher(uow, self.clock, voucher).entry_id
            assert entry is not None  # noqa: S101
            return entry

    def open_month_of(self, day: date) -> None:
        number = (day.year * 12 + day.month) - (OPENS.year * 12 + OPENS.month) + 1
        with self.as_("accountant") as uow:
            for period in periods_of(uow, years_of(uow)[-1].id):
                if period.number <= number and period.status == "future":
                    open_period(uow, self.clock, period.id)

    def close(self, number: int) -> None:
        with self.as_("accountant") as uow:
            period = self.period(uow, number)
            request = ask_to_close(uow, self.clock, period, "Everything of this month is in").id
        with self.as_("treasurer") as uow:
            decide_request(
                uow,
                self.clock,
                request,
                approve=True,
                reason="Compared with the bank",
                more=(open_items_agree, vendor_items_agree),
            )

    def finish_year(self) -> None:
        """Closes the months, posts what the auditor asked for, and closes the year."""
        for number in range(1, 13):
            self.close(number)
        with self.as_("accountant") as uow:
            open_period(uow, self.clock, self.period(uow, 13))
        for one in written():
            if one.entry_type == EntryType.AUDIT_ADJUSTMENT:
                self.enter(one)
        self.close(13)

    def start_next_year(self) -> None:
        with self.as_("accountant") as uow:
            add_next_year(uow, self.clock)

    @staticmethod
    def period(uow: SocietyUnitOfWork, number: int) -> uuid.UUID:
        """Of the first year."""
        return next(one.id for one in periods_of(uow, years_of(uow)[-1].id) if one.number == number)


def _fund(books: Books, name: str) -> uuid.UUID:
    return next(row.id for row in books.funds.values() if row.name == name)


def lines_of(uow: SocietyUnitOfWork, sides: Sequence[Side]) -> list[Line]:
    books = Books(uow)
    codes = {row.code: row for row in books.accounts.values()}
    deposits = {
        row.reference: row.id
        for row in uow.session.execute(select(Investment.reference, Investment.id))
    }
    parties = {
        row.display_name: row.id
        for row in uow.session.execute(select(Party.display_name, Party.id))
    }
    lines = []
    for code, fund, amount, *of in sides:
        named = None
        if of:
            (name,) = of
            named = (
                SubLedger(SubLedgerKind.INVESTMENT, deposits[name])
                if name in deposits
                else SubLedger(SubLedgerKind.PARTY, parties[name])
            )
        value = Decimal(amount)
        lines.append(
            Line(
                codes[code].id,
                _fund(books, fund),
                debit=max(value, Decimal(0)),
                credit=max(-value, Decimal(0)),
                sub_ledger=named,
            )
        )
    return lines


def add_register(uow: SocietyUnitOfWork, clock: Clock) -> None:
    """The flats with one owner each, and the guards. Skips what is there."""
    edited = {"society_id": uow.society_id, "version": 1, "created_at": clock.now()}
    edited["updated_at"] = clock.now()

    def party(name: str, kind: str) -> Party:
        row = Party(
            id=uuid.uuid7(), kind=kind, display_name=name, sort_key=sort_key(name), **edited
        )
        uow.session.add(row)
        uow.session.flush()
        return row

    party(GUARDS, "organisation")
    present = set(uow.session.scalars(select(Unit.label)))
    for unit in insert_units(
        uow, clock, [NewUnit(label) for label in FLATS if label not in present]
    ):
        owner = party(FLATS[unit.label], "person")
        tenure = OwnershipTenure(
            id=uuid.uuid7(),
            society_id=uow.society_id,
            unit_id=unit.id,
            basis="unknown",
            shares_stated=False,
            primary_party_id=owner.id,
            period=Range(date(2015, 4, 1), None),
            created_at=clock.now(),
        )
        uow.session.add(tenure)
        uow.session.flush()
        uow.session.add(
            OwnershipShare(
                id=uuid.uuid7(),
                society_id=uow.society_id,
                tenure_id=tenure.id,
                party_id=owner.id,
                position=1,
            )
        )
    uow.session.flush()
