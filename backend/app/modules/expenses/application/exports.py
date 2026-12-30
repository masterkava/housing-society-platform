"""What this module adds to the export of the books."""

from sqlalchemy import select

from app.core.database import SocietyUnitOfWork
from app.modules.accounting.public import BookFile, Books, Span
from app.modules.expenses.application.common import READ, READ_PAYMENTS
from app.modules.expenses.application.items import all_vendors, names_of_vendors
from app.modules.expenses.application.registers import gst_purchases, tds_register
from app.modules.expenses.infrastructure.tables import PaymentVoucher, VendorInvoice
from app.shared.tables import Table


def _bills(uow: SocietyUnitOfWork, span: Span) -> Table:
    """By the day in the books. Also those that were taken back later."""
    uow.authorise(READ)
    names = names_of_vendors(uow, list(all_vendors(uow).values()))
    rows = uow.session.scalars(
        select(VendorInvoice)
        .where(
            VendorInvoice.society_id == uow.society_id,
            VendorInvoice.status.in_(("posted", "cancelled")),
            VendorInvoice.entered_on.between(span.start, span.end),
        )
        .order_by(VendorInvoice.entered_on, VendorInvoice.id)
    )
    return Table(
        (
            "Number", "In the books on", "Kind", "Vendor", "Vendor's number", "Bill date", "Due on",
            "What it is for", "Taxable value", "GST", "Total", "TDS", "Advance used", "Held back",
            "To pay", "Resolution", "State today", "Taken back on",
        ),
        [
            (
                row.number, row.entered_on, row.kind, names[row.vendor_id], row.their_number,
                row.invoice_date, row.due_on, row.narration, row.taxable, row.gst, row.total,
                row.tds, row.advance_used, row.retention, row.payable, row.resolution, row.status,
                row.cancel_on if row.status == "cancelled" else None,
            )
            for row in rows
        ],
    )  # fmt: skip


def _payments(uow: SocietyUnitOfWork, span: Span) -> Table:
    uow.authorise(READ_PAYMENTS)
    books, names = Books(uow), names_of_vendors(uow, list(all_vendors(uow).values()))
    rows = uow.session.scalars(
        select(PaymentVoucher)
        .where(
            PaymentVoucher.society_id == uow.society_id,
            PaymentVoucher.status.in_(("paid", "cancelled")),
            PaymentVoucher.entered_on.between(span.start, span.end),
        )
        .order_by(PaymentVoucher.entered_on, PaymentVoucher.id)
    )
    return Table(
        (
            "Number", "In the books on", "Paid on", "Kind", "Vendor", "What it is for", "Paid from",
            "How", "Reference", "Amount", "TDS", "Paid", "State today", "Taken back on",
        ),
        [
            (
                row.number, row.entered_on, row.paid_on, row.kind,
                names[row.vendor_id] if row.vendor_id else None, row.purpose,
                books.accounts[row.money_account_id].name, row.method, row.reference, row.amount,
                row.tds, row.net, row.status, row.cancel_on if row.status == "cancelled" else None,
            )
            for row in rows
        ],
    )  # fmt: skip


def _tds(uow: SocietyUnitOfWork, span: Span) -> Table:
    """Without the PAN, which whoever pays the tax sees on screen."""
    return Table(
        (
            "Kept back on", "Vendor", "Document", "Section", "Amount it is on", "Rate %", "TDS",
            "Due by", "Paid to the government on", "Challan",
        ),
        [
            (
                one.tax.withheld_on, one.name, one.document, one.tax.section, one.tax.base,
                one.tax.rate, one.tax.amount, one.due_on, one.tax.deposited_on, one.challan,
            )
            for one in tds_register(uow, span.start, span.end)
        ],
    )  # fmt: skip


def _gst(uow: SocietyUnitOfWork, span: Span) -> Table:
    return Table(
        (
            "Vendor", "GSTIN", "Vendor's number", "Bill date", "In the books on", "Kind",
            "Reverse charge", "Rate %", "Taxable value", "CGST", "SGST", "IGST", "Claimed",
        ),
        [
            (
                one.name, one.vendor.gstin, one.bill.their_number, one.bill.invoice_date,
                one.bill.entered_on, one.bill.kind, "yes" if one.bill.reverse_charge else None,
                one.rate, one.taxable, one.central, one.state, one.integrated, one.claimed,
            )
            for one in gst_purchases(uow, span.start, span.end)
        ],
    )  # fmt: skip


EXPENSE_FILES = (
    BookFile("vendor-bills", _bills),
    BookFile("vendor-payments", _payments),
    BookFile("tds", _tds),
    BookFile("gst-purchases", _gst),
)
