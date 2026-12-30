"""A bill as it is printed or sent. It is drawn from the bill itself whenever somebody asks, because
a bill never changes (ADR-046). The callers have checked who may read it."""

import uuid
from datetime import timedelta

from sqlalchemy import select

from app.core.database import SocietyUnitOfWork
from app.core.paper import Highlight, Note, Paper, Sum, Table
from app.modules.accounting.public import ZERO
from app.modules.billing.application.statements import InvoiceDetail, read_invoice
from app.modules.billing.domain.explaining import how_charged, plain
from app.modules.billing.infrastructure.tables import Invoice, TaxLine
from app.modules.society.public import letterhead
from app.shared.wording import day_name, figure, rupees, span_name

NAMES = {"regular": "Bill", "supplementary": "Extra bill", "replacement": "Bill, made again"}
OLD_BOOKS = "From the old books"
ONE_DAY = timedelta(days=1)


def read_bill_paper(uow: SocietyUnitOfWork, invoice_id: uuid.UUID) -> Paper:
    return bill_paper(uow, read_invoice(uow, invoice_id))


def bill_paper(uow: SocietyUnitOfWork, found: InvoiceDetail) -> Paper:
    bill = found.shown.invoice
    payable = max(bill.total + bill.brought_forward, ZERO)
    sums = [Sum("This bill", figure(bill.total), strong=True)]
    if bill.brought_forward:
        before = "Unpaid from before" if bill.brought_forward > 0 else "Paid in advance"
        sums += [
            Sum(before, figure(bill.brought_forward)),
            Sum("To be paid", figure(payable), strong=True),
        ]
    charges = Table(
        ("What for", "How it comes about", "Amount (₹)"),
        [
            (one.name, how_charged(one.inputs) if one.kind == "charge" else "", figure(one.amount))
            for one in found.lines
        ],
        sums=sums,
    )
    notes = [Note(bill.payment_note, "How to pay")] if bill.payment_note else []
    if bill.kind == "replacement":
        notes.append(Note("It takes the place of a cancelled bill."))
    return Paper(
        society=letterhead(uow),
        title=NAMES[bill.kind],
        number=bill.number,
        dated=bill.bill_date,
        warning="This bill was cancelled." if found.shown.state == "cancelled" else None,
        facts=[
            ("Billed to", bill.billed_to),
            ("Flat", bill.flat),
            ("For", span_name(bill.starts_on, bill.ends_on)),
            ("Date", day_name(bill.bill_date)),
        ],
        amount=Highlight(
            "To be paid", rupees(payable), f"by {day_name(bill.due_on)}" if payable else None
        ),
        tables=[charges, *_tax(uow, bill), *_interest(found)],
        notes=notes,
        footer="Made by the program. It needs no signature.",
    )


def _tax(uow: SocietyUnitOfWork, bill: Invoice) -> list[Table]:
    line = uow.session.scalar(
        select(TaxLine).where(
            TaxLine.society_id == uow.society_id,
            TaxLine.document_type == "invoice",
            TaxLine.document_id == bill.id,
            TaxLine.treatment == "taxed",
        )
    )
    if line is None:
        return []
    half = f"{plain(str(line.rate / 2))}%"
    taxable = figure(line.taxable)
    return [
        Table(
            ("Tax", "Service code", "Taxed (₹)", "Rate", "Tax (₹)"),
            [
                ("Central GST", line.service_code, taxable, half, figure(line.central)),
                ("State GST", line.service_code, taxable, half, figure(line.state)),
            ],
            figures=3,
            title="GST in this bill",
        )
    ]


def _interest(found: InvoiceDetail) -> list[Table]:
    rows = []
    for one in found.interest:
        days = one.row.days
        if days.lower and days.upper:
            rows.append(
                (
                    one.reference or OLD_BOOKS,
                    f"{day_name(days.lower)} to {day_name(days.upper - ONE_DAY)}",
                    str((days.upper - days.lower).days),
                    figure(one.row.principal),
                    f"{plain(str(one.row.percent))}%",
                    figure(one.row.amount),
                )
            )
    if not rows:
        return []
    columns = ("Late bill", "For", "Days", "On (₹)", "A year", "Interest (₹)")
    return [Table(columns, rows, figures=4, title="How the interest comes about")]
