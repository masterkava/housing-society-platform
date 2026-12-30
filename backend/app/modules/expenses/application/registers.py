"""What a professional needs: how old the debts to vendors are, and the registers of tax."""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select

from app.core.database import SocietyUnitOfWork
from app.modules.accounting.public import ZERO, Books, balances
from app.modules.expenses.application.budgets import read_lines
from app.modules.expenses.application.common import READ, READ_PAYMENTS
from app.modules.expenses.application.items import (
    SIDES,
    all_vendors,
    items_left,
    names_of_vendors,
)
from app.modules.expenses.domain.figures import part_of
from app.modules.expenses.domain.withholding import deposit_due
from app.modules.expenses.infrastructure.tables import (
    PaymentVoucher,
    Vendor,
    VendorInvoice,
    Withholding,
)

# The last day of each group, in days after the due date.
AGES = (0, 30, 60, 90)


@dataclass(frozen=True)
class AgeingRow:
    vendor_id: uuid.UUID
    name: str
    # Not yet due, up to 30, 60 and 90 days late, and later.
    amounts: Sequence[Decimal]
    owed: Decimal
    held_back: Decimal
    advance: Decimal


@dataclass(frozen=True)
class Ageing:
    as_of: date
    rows: Sequence[AgeingRow]
    totals: AgeingRow
    # The same three from the ledger.
    owed_in_books: Decimal
    held_back_in_books: Decimal
    advance_in_books: Decimal


def vendor_ageing(uow: SocietyUnitOfWork, as_of: date) -> Ageing:
    uow.authorise(READ_PAYMENTS)
    books = Books(uow)
    vendors = all_vendors(uow)
    names = names_of_vendors(uow, list(vendors.values()))
    ages: dict[uuid.UUID, list[Decimal]] = defaultdict(lambda: [ZERO] * (len(AGES) + 1))
    others: dict[tuple[uuid.UUID, str], Decimal] = defaultdict(lambda: ZERO)
    for one in items_left(uow, as_of=as_of):
        vendor_id = one.item.vendor_id
        ages[vendor_id]
        if one.item.side == "payable":
            late = (as_of - one.item.due_on).days
            ages[vendor_id][sum(late > limit for limit in AGES)] += one.unpaid
        else:
            others[vendor_id, one.item.side] += one.unpaid
    rows = [
        AgeingRow(
            vendor_id,
            names[vendor_id],
            amounts,
            sum(amounts, ZERO),
            others[vendor_id, "retention"],
            others[vendor_id, "advance"],
        )
        for vendor_id, amounts in ages.items()
    ]
    rows.sort(key=lambda one: one.name.casefold())
    totals = AgeingRow(
        uuid.UUID(int=0),
        "",
        [sum((row.amounts[at] for row in rows), ZERO) for at in range(len(AGES) + 1)],
        sum((row.owed for row in rows), ZERO),
        sum((row.held_back for row in rows), ZERO),
        sum((row.advance for row in rows), ZERO),
    )
    in_books: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for (account_id, _), moved in balances(uow, until=as_of).items():
        in_books[account_id] += moved.net

    def booked(side: str) -> Decimal:
        return in_books[books.system[SIDES[side]].id]

    return Ageing(as_of, rows, totals, -booked("payable"), -booked("retention"), booked("advance"))


@dataclass(frozen=True)
class TaxRow:
    tax: Withholding
    vendor: Vendor
    name: str
    # The number of the bill or of the payment.
    document: str | None
    due_on: date
    challan: str | None
    waiting: bool


def tds_register(
    uow: SocietyUnitOfWork,
    start: date | None = None,
    end: date | None = None,
    *,
    unpaid: bool = False,
) -> list[TaxRow]:
    """Tax kept back between two days, or all that nobody has asked to pay yet."""
    uow.authorise(READ_PAYMENTS)
    query = select(Withholding).where(
        Withholding.society_id == uow.society_id, Withholding.cancelled_on.is_(None)
    )
    if unpaid:
        query = query.where(Withholding.payment_id.is_(None))
    if start:
        query = query.where(Withholding.withheld_on >= start)
    if end:
        query = query.where(Withholding.withheld_on <= end)
    rows = uow.session.scalars(query.order_by(Withholding.withheld_on, Withholding.id)).all()
    vendors = all_vendors(uow)
    names = names_of_vendors(uow, list(vendors.values()))
    documents = {one.document_id for one in rows}
    bills = uow.session.execute(
        select(VendorInvoice.id, VendorInvoice.their_number).where(
            VendorInvoice.society_id == uow.society_id, VendorInvoice.id.in_(documents)
        )
    )
    payments = {
        row.id: row
        for row in uow.session.scalars(
            select(PaymentVoucher).where(
                PaymentVoucher.society_id == uow.society_id,
                PaymentVoucher.id.in_(documents | {one.payment_id for one in rows}),
            )
        )
    }
    numbers = {row.id: row.their_number for row in bills} | {
        key: row.number for key, row in payments.items()
    }
    return [
        TaxRow(
            one,
            vendors[one.vendor_id],
            names[one.vendor_id],
            numbers.get(one.document_id),
            deposit_due(one.withheld_on),
            payments[one.payment_id].reference if one.payment_id else None,
            one.payment_id is not None and one.deposited_on is None,
        )
        for one in rows
    ]


@dataclass(frozen=True)
class GstRow:
    bill: VendorInvoice
    vendor: Vendor
    name: str
    rate: Decimal
    # A credit note lowers all of these.
    taxable: Decimal
    central: Decimal
    state: Decimal
    integrated: Decimal
    claimed: Decimal


def gst_purchases(uow: SocietyUnitOfWork, start: date, end: date) -> list[GstRow]:
    """Tax on bills of vendors by rate, for whoever files the returns."""
    uow.authorise(READ_PAYMENTS)
    vendors = all_vendors(uow)
    names = names_of_vendors(uow, list(vendors.values()))
    found = []
    for row in uow.session.scalars(
        select(VendorInvoice)
        .where(
            VendorInvoice.society_id == uow.society_id,
            VendorInvoice.status == "posted",
            VendorInvoice.entered_on.between(start, end),
        )
        .order_by(VendorInvoice.entered_on, VendorInvoice.id)
    ):
        sign = -1 if row.kind == "credit_note" else 1
        rates: dict[Decimal, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO, ZERO])
        for line in read_lines(row):
            if line.gst_rate:
                sums = rates[line.gst_rate]
                sums[0] += line.amount
                sums[1] += line.gst
                sums[2] += line.gst if line.claim_gst else ZERO
        for rate, (taxable, gst, claimed) in sorted(rates.items()):
            central, state = part_of(gst, [Decimal(1), Decimal(1)])
            if row.between_states:
                central = state = ZERO
            found.append(
                GstRow(
                    row,
                    vendors[row.vendor_id],
                    names[row.vendor_id],
                    rate,
                    sign * taxable,
                    sign * central,
                    sign * state,
                    sign * gst if row.between_states else ZERO,
                    sign * claimed,
                )
            )
    return found


@dataclass(frozen=True)
class Waiting:
    """How many of each wait for somebody."""

    bills: int
    bills_second: int
    payments: int
    payments_second: int
    to_pay: int
    to_cancel: int
    owed: Decimal
    overdue: Decimal
    tax_to_pay: Decimal


def what_waits(uow: SocietyUnitOfWork, today: date) -> Waiting:
    uow.authorise(READ)
    counts: dict[tuple[str, str], int] = defaultdict(int)
    to_cancel = 0
    for name, table in (("bills", VendorInvoice), ("payments", PaymentVoucher)):
        for status, number in uow.session.execute(
            select(table.status, func.count())
            .where(table.society_id == uow.society_id)
            .group_by(table.status)
        ):
            counts[name, status] = number
        to_cancel += (
            uow.session.scalar(
                select(func.count()).where(
                    table.society_id == uow.society_id,
                    table.cancel_asked_at.is_not(None),
                    table.status != "cancelled",
                )
            )
            or 0
        )
    owed = [one for one in items_left(uow) if one.item.side == "payable"]
    tax = uow.session.scalar(
        select(func.sum(Withholding.amount)).where(
            Withholding.society_id == uow.society_id,
            Withholding.deposited_on.is_(None),
            Withholding.cancelled_on.is_(None),
        )
    )
    return Waiting(
        bills=counts["bills", "submitted"],
        bills_second=counts["bills", "seconding"],
        payments=counts["payments", "submitted"],
        payments_second=counts["payments", "seconding"],
        to_pay=counts["payments", "approved"],
        to_cancel=to_cancel,
        owed=sum((one.unpaid for one in owed), ZERO),
        overdue=sum((one.unpaid for one in owed if one.item.due_on < today), ZERO),
        tax_to_pay=tax or ZERO,
    )
