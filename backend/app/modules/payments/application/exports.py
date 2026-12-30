"""What this module adds to the export of the books."""

from sqlalchemy import and_, select

from app.core.database import SocietyUnitOfWork
from app.modules.accounting.public import BookFile, Span
from app.modules.payments.application.recording import READ
from app.modules.payments.infrastructure.tables import IncomingPayment, Receipt
from app.shared.tables import Table


def _receipts(uow: SocietyUnitOfWork, span: Span) -> Table:
    """Also those that no longer count, because a cheque bounced or the payment was cancelled."""
    uow.authorise(READ)
    rows = uow.session.execute(
        select(Receipt, IncomingPayment)
        .join(
            IncomingPayment,
            and_(
                IncomingPayment.society_id == Receipt.society_id,
                IncomingPayment.id == Receipt.payment_id,
            ),
        )
        .where(
            Receipt.society_id == uow.society_id,
            Receipt.receipt_date.between(span.start, span.end),
        )
        .order_by(Receipt.receipt_date, Receipt.serial)
    )
    return Table(
        (
            "Receipt", "Date", "Flat", "Member", "Amount", "Kept as advance", "Paid by", "How",
            "Reference", "Bank", "Cheque date", "Paid on", "In the books on", "State today",
            "Cleared on", "Bounced on", "Cancelled on",
        ),
        [
            (
                one.number, one.receipt_date, one.flat, one.member, one.amount, one.advance,
                paid.payer, paid.method, paid.reference, paid.bank_name, paid.cheque_date,
                paid.paid_on, paid.entered_on, paid.status, paid.cleared_on, paid.bounced_on,
                paid.cancelled_on,
            )
            for one, paid in rows
        ],
    )  # fmt: skip


PAYMENT_FILES = (BookFile("receipts", _receipts),)
