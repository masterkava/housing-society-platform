"""A receipt as it is printed or sent (ADR-046)."""

import uuid

from app.core.database import SocietyUnitOfWork
from app.core.paper import Highlight, Note, Paper
from app.modules.payments.application.reading import ReceiptShown, my_receipt, read_receipt
from app.modules.payments.application.recording import METHODS, UNTIL_CLEARED
from app.modules.society.public import letterhead
from app.shared.wording import Catalogue, Language, day_name, in_words, rupees, translate

WORDS: Catalogue = {
    "Receipt": ("पावती", "रसीद"),
    "Received from": ("कोणाकडून मिळाले", "किससे मिला"),
    "Flat": ("फ्लॅट", "फ़्लैट"),
    "In words": ("अक्षरी", "शब्दों में"),
    "Date": ("तारीख", "तारीख"),
    "Paid by": ("कसे भरले", "भुगतान का तरीका"),
    "Cash": ("रोख", "नकद"),
    "Cheque": ("चेक", "चेक"),
    "Bank transfer": ("बँक ट्रान्सफर", "बैंक ट्रांसफ़र"),
    "Cheque number": ("चेक क्रमांक", "चेक नंबर"),
    "Reference": ("संदर्भ क्रमांक", "संदर्भ संख्या"),
    "Bank": ("बँक", "बैंक"),
    "Date on the cheque": ("चेकवरील तारीख", "चेक पर तारीख"),
    "Handed over by": ("कोणी दिले", "किसने दिया"),
    "Kept in advance": ("आगाऊ म्हणून ठेवले", "अग्रिम के रूप में रखा गया"),
    "Part of a payment of {amount}.": (
        "भरलेल्या {amount} पैकी एक भाग.",
        "{amount} के भुगतान का एक हिस्सा।",
    ),
    "This receipt counts once the bank has the money of the cheque.": (
        "चेकचे पैसे बँकेत जमा झाल्यावरच ही पावती ग्राह्य धरली जाईल.",
        "चेक के पैसे बैंक में जमा होने पर ही यह रसीद मान्य होगी।",
    ),
    "This receipt no longer counts.": ("ही पावती आता ग्राह्य नाही.", "यह रसीद अब मान्य नहीं है।"),
    "Received": ("मिळालेली रक्कम", "मिली हुई रकम"),
    "Made by the program. It needs no signature.": (
        "हे संगणकाने तयार केले आहे. सहीची गरज नाही.",
        "यह कंप्यूटर से बनाया गया है। हस्ताक्षर की ज़रूरत नहीं।",
    ),
}


def read_receipt_paper(uow: SocietyUnitOfWork, receipt_id: uuid.UUID) -> Paper:
    return _paper(uow, read_receipt(uow, receipt_id))


def my_receipt_paper(
    uow: SocietyUnitOfWork, receipt_id: uuid.UUID, language: Language = Language.ENGLISH
) -> Paper:
    return _paper(uow, my_receipt(uow, receipt_id), language)


def _paper(
    uow: SocietyUnitOfWork, found: ReceiptShown, language: Language = Language.ENGLISH
) -> Paper:
    def say(text: str, **values: str) -> str:
        return translate(WORDS, language, text, **values)

    receipt, payment = found.receipt, found.payment
    cheque = payment.method == "cheque"
    written_on = payment.cheque_date
    facts = (
        ("Received from", receipt.member),
        ("Flat", receipt.flat),
        ("In words", in_words(receipt.amount)),
        ("Date", day_name(receipt.receipt_date, language)),
        ("Paid by", say(METHODS[payment.method])),
        ("Cheque number" if cheque else "Reference", payment.reference),
        ("Bank", payment.bank_name),
        (
            "Date on the cheque",
            day_name(written_on, language) if written_on else None,
        ),
        ("Handed over by", payment.payer),
        ("Kept in advance", rupees(receipt.advance) if receipt.advance else None),
    )
    notes = []
    if payment.amount != receipt.amount:
        notes.append(Note(say("Part of a payment of {amount}.", amount=rupees(payment.amount))))
    if payment.status == "in_hand":
        notes.append(Note(say(UNTIL_CLEARED)))
    void = payment.status in ("bounced", "cancelled")
    return Paper(
        society=letterhead(uow, language),
        title=say("Receipt"),
        number=receipt.number,
        dated=receipt.receipt_date,
        warning=say("This receipt no longer counts.") if void else None,
        facts=[(say(name), value) for name, value in facts if value],
        amount=Highlight(say("Received"), rupees(receipt.amount)),
        notes=notes,
        footer=say("Made by the program. It needs no signature."),
        language=language,
    )
