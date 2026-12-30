"""A receipt as it is printed or sent (ADR-046)."""

import uuid

from app.core.database import SocietyUnitOfWork
from app.core.paper import Highlight, Note, Paper
from app.modules.payments.application.reading import ReceiptShown, my_receipt, read_receipt
from app.modules.payments.application.recording import METHODS, UNTIL_CLEARED
from app.modules.society.public import letterhead
from app.shared.wording import day_name, in_words, rupees


def read_receipt_paper(uow: SocietyUnitOfWork, receipt_id: uuid.UUID) -> Paper:
    return _paper(uow, read_receipt(uow, receipt_id))


def my_receipt_paper(uow: SocietyUnitOfWork, receipt_id: uuid.UUID) -> Paper:
    return _paper(uow, my_receipt(uow, receipt_id))


def _paper(uow: SocietyUnitOfWork, found: ReceiptShown) -> Paper:
    receipt, payment = found.receipt, found.payment
    cheque = payment.method == "cheque"
    facts = (
        ("Received from", receipt.member),
        ("Flat", receipt.flat),
        ("In words", in_words(receipt.amount)),
        ("Date", day_name(receipt.receipt_date)),
        ("Paid by", METHODS[payment.method]),
        ("Cheque number" if cheque else "Reference", payment.reference),
        ("Bank", payment.bank_name),
        ("Date on the cheque", day_name(payment.cheque_date) if payment.cheque_date else None),
        ("Handed over by", payment.payer),
        ("Kept in advance", rupees(receipt.advance) if receipt.advance else None),
    )
    notes = []
    if payment.amount != receipt.amount:
        notes.append(Note(f"Part of a payment of {rupees(payment.amount)}."))
    if payment.status == "in_hand":
        notes.append(Note(UNTIL_CLEARED))
    void = payment.status in ("bounced", "cancelled")
    return Paper(
        society=letterhead(uow),
        title="Receipt",
        number=receipt.number,
        dated=receipt.receipt_date,
        warning="This receipt no longer counts." if void else None,
        facts=[(name, value) for name, value in facts if value],
        amount=Highlight("Received", rupees(receipt.amount)),
        notes=notes,
        footer="Made by the program. It needs no signature.",
    )
