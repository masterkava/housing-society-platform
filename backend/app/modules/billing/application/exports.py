"""What this module adds to the export of the books."""

import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping
from decimal import Decimal

from sqlalchemy import and_, select

from app.core.database import SocietyUnitOfWork
from app.modules.accounting.public import ZERO, BookFile, Books, Span
from app.modules.billing.application.accounts import show_accounts
from app.modules.billing.application.common import READ_ACCOUNTS
from app.modules.billing.application.gst import gst_charged
from app.modules.billing.application.statements import read_ageing, with_state
from app.modules.billing.infrastructure.tables import (
    Invoice,
    InvoiceLine,
    Note,
    NoteLine,
    OpenItem,
)
from app.shared.tables import Table

_KINDS = ("charge", "interest", "tax", "rounding")


def _by_kind(
    lines: Iterable[tuple[uuid.UUID, str, Decimal]],
) -> Mapping[uuid.UUID, Mapping[str, Decimal]]:
    sums: dict[uuid.UUID, dict[str, Decimal]] = defaultdict(lambda: dict.fromkeys(_KINDS, ZERO))
    for document_id, kind, amount in lines:
        sums[document_id][kind] += amount
    return sums


def _bills(uow: SocietyUnitOfWork, span: Span) -> Table:
    uow.authorise(READ_ACCOUNTS)
    mine = (
        Invoice.society_id == uow.society_id,
        Invoice.bill_date.between(span.start, span.end),
    )
    bills = uow.session.scalars(
        select(Invoice).where(*mine).order_by(Invoice.bill_date, Invoice.serial)
    ).all()
    sums = _by_kind(
        (row.invoice_id, row.kind, row.amount)
        for row in uow.session.execute(
            select(InvoiceLine.invoice_id, InvoiceLine.kind, InvoiceLine.amount)
            .join(Invoice, _LINE_OF_BILL)
            .where(*mine)
        )
    )
    return Table(
        (
            "Bill", "Date", "Due on", "Kind", "Flat", "Billed to", "From", "Until", "Charges",
            "Interest", "GST", "Rounding", "Total", "State today", "Unpaid today",
        ),
        [
            (
                bill.number, bill.bill_date, bill.due_on, bill.kind, bill.flat, bill.billed_to,
                bill.starts_on, bill.ends_on, *(sums[bill.id][kind] for kind in _KINDS), bill.total,
                shown.state, shown.unpaid,
            )
            for shown in with_state(uow, bills)
            for bill in (shown.invoice,)
        ],
    )  # fmt: skip


_LINE_OF_BILL = and_(
    Invoice.society_id == InvoiceLine.society_id, Invoice.id == InvoiceLine.invoice_id
)


def _bill_lines(uow: SocietyUnitOfWork, span: Span) -> Table:
    """Each charge and each interest on its own."""
    uow.authorise(READ_ACCOUNTS)
    books = Books(uow)
    rows = uow.session.execute(
        select(
            Invoice.number,
            Invoice.bill_date,
            Invoice.flat,
            Invoice.billed_to,
            InvoiceLine.name,
            InvoiceLine.kind,
            InvoiceLine.fund_id,
            InvoiceLine.account_id,
            InvoiceLine.amount,
        )
        .join(Invoice, _LINE_OF_BILL)
        .where(
            InvoiceLine.society_id == uow.society_id,
            Invoice.bill_date.between(span.start, span.end),
        )
        .order_by(Invoice.bill_date, Invoice.serial, InvoiceLine.position)
    )
    return Table(
        (
            "Bill", "Date", "Flat", "Billed to", "Line", "Kind", "Fund", "Account code", "Account",
            "Amount",
        ),
        [
            (
                *row[:6],
                books.funds[row.fund_id].name,
                books.accounts[row.account_id].code,
                books.accounts[row.account_id].name,
                row.amount,
            )
            for row in rows
        ],
    )  # fmt: skip


def _notes(uow: SocietyUnitOfWork, span: Span) -> Table:
    uow.authorise(READ_ACCOUNTS)
    mine = (Note.society_id == uow.society_id, Note.note_date.between(span.start, span.end))
    rows = uow.session.execute(
        select(Note, OpenItem.reference)
        .outerjoin(
            OpenItem, and_(OpenItem.society_id == Note.society_id, OpenItem.id == Note.item_id)
        )
        .where(*mine)
        .order_by(Note.note_date, Note.kind, Note.serial)
    ).all()
    sums = _by_kind(
        (row.note_id, row.kind, row.amount)
        for row in uow.session.execute(
            select(NoteLine.note_id, NoteLine.kind, NoteLine.amount)
            .join(Note, and_(Note.society_id == NoteLine.society_id, Note.id == NoteLine.note_id))
            .where(*mine)
        )
    )
    accounts = {
        one.account.id: one for one in show_accounts(uow, {note.account_id for note, _ in rows})
    }
    return Table(
        (
            "Note", "Date", "Kind", "Cause", "Reason", "Flat", "Member", "Corrects", "Charges",
            "Interest", "GST", "Rounding", "Total",
        ),
        [
            (
                note.number, note.note_date, note.kind, note.cause, note.reason,
                accounts[note.account_id].flat, accounts[note.account_id].party, corrects,
                *(sums[note.id][kind] for kind in _KINDS), note.total,
            )
            for note, corrects in rows
        ],
    )  # fmt: skip


def _dues(uow: SocietyUnitOfWork, span: Span) -> Table:
    """Who owed something at the end of the last day."""
    found = read_ageing(uow, span.end)
    return Table(
        (
            "Flat", "Member", "Former owner", "Not due yet", "Up to 30 days late", "31 to 60 days",
            "61 to 90 days", "Over 90 days", "Total",
        ),
        [
            *(
                (
                    row.account.flat,
                    row.account.party,
                    "yes" if row.account.account.closed_to_bills_on else None,
                    *row.amounts,
                    row.total,
                )
                for row in found.rows
            ),
            ("Total", None, None, *found.totals, sum(found.totals, ZERO)),
        ],
    )  # fmt: skip


def _gst(uow: SocietyUnitOfWork, span: Span) -> Table:
    found = gst_charged(uow, span.start, span.end)
    return Table(
        (
            "Document", "Date", "Kind", "Flat", "Member", "Service code", "Rate %", "Taxable value",
            "Exempt value", "CGST", "SGST", "IGST",
        ),
        [
            (
                one.number, one.on, one.kind, one.flat, one.member, one.service_code,
                one.rate.quantize(Decimal("0.01")), one.sums.taxable, one.sums.exempt,
                one.sums.central, one.sums.state, one.sums.integrated,
            )
            for one in found.documents
        ],
    )  # fmt: skip


BILLING_FILES = (
    BookFile("bills", _bills),
    BookFile("bill-lines", _bill_lines),
    BookFile("credit-debit-notes", _notes),
    BookFile("dues", _dues),
    BookFile("gst-charged", _gst),
)
