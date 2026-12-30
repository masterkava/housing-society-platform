"""A bill as it is printed or sent. It is drawn from the bill itself whenever somebody asks, because
a bill never changes (ADR-046). The callers have checked who may read it."""

import uuid
from collections.abc import Callable
from datetime import timedelta

from sqlalchemy import select

from app.core.database import SocietyUnitOfWork
from app.core.paper import Highlight, Note, Paper, Sum, Table
from app.modules.accounting.public import ZERO
from app.modules.billing.application.statements import InvoiceDetail, read_invoice
from app.modules.billing.domain.explaining import how_charged, plain
from app.modules.billing.infrastructure.tables import Invoice, TaxLine
from app.modules.society.public import letterhead
from app.shared.wording import (
    Catalogue,
    Language,
    day_name,
    figure,
    from_to,
    rupees,
    span_name,
    translate,
)

NAMES = {"regular": "Bill", "supplementary": "Extra bill", "replacement": "Bill, made again"}
OLD_BOOKS = "From the old books"
ONE_DAY = timedelta(days=1)

type Say = Callable[[str], str]

WORDS: Catalogue = {
    "Bill": ("बिल", "बिल"),
    "Extra bill": ("जादा बिल", "अतिरिक्त बिल"),
    "Bill, made again": ("बिल, पुन्हा तयार केलेले", "बिल, दोबारा बनाया गया"),
    "From the old books": ("जुन्या हिशोबातील", "पुराने हिसाब से"),
    "This bill": ("या बिलाची रक्कम", "इस बिल की रकम"),
    "Unpaid from before": ("आधीची बाकी", "पहले का बकाया"),
    "Paid in advance": ("आगाऊ भरलेली रक्कम", "अग्रिम भुगतान"),
    "To be paid": ("भरायची रक्कम", "भुगतान की रकम"),
    "by {day}": ("{day} पर्यंत", "{day} तक"),
    "What for": ("कशासाठी", "किसलिए"),
    "How it comes about": ("कसे आकारले", "कैसे लगा"),
    "Amount (₹)": ("रक्कम (₹)", "रकम (₹)"),
    "How to pay": ("कसे भरायचे", "भुगतान कैसे करें"),
    "It takes the place of a cancelled bill.": (
        "हे बिल रद्द केलेल्या बिलाच्या जागी आहे.",
        "यह बिल रद्द किए गए बिल की जगह है।",
    ),
    "This bill was cancelled.": ("हे बिल रद्द केले आहे.", "यह बिल रद्द किया गया है।"),
    "Billed to": ("कोणाच्या नावे", "किसके नाम"),
    "Flat": ("फ्लॅट", "फ़्लैट"),
    "For": ("कालावधी", "अवधि"),
    "Date": ("तारीख", "तारीख"),
    "Made by the program. It needs no signature.": (
        "हे संगणकाने तयार केले आहे. सहीची गरज नाही.",
        "यह कंप्यूटर से बनाया गया है। हस्ताक्षर की ज़रूरत नहीं।",
    ),
    # The lines that the program adds to a bill itself.
    "Interest on overdue amounts": ("थकीत रकमेवरील व्याज", "बकाया रकम पर ब्याज"),
    "GST": ("GST", "GST"),
    "Rounding": ("पूर्णांक फरक", "पूर्णांक अंतर"),
    "Tax": ("कर", "कर"),
    "Service code": ("सेवा कोड", "सेवा कोड"),
    "Taxed (₹)": ("करपात्र रक्कम (₹)", "कर योग्य रकम (₹)"),
    "Rate": ("दर", "दर"),
    "Tax (₹)": ("कर (₹)", "कर (₹)"),
    "Central GST": ("केंद्रीय GST", "केंद्रीय GST"),
    "State GST": ("राज्य GST", "राज्य GST"),
    "GST in this bill": ("या बिलातील GST", "इस बिल में GST"),
    "Late bill": ("थकीत बिल", "बकाया बिल"),
    "Days": ("दिवस", "दिन"),
    "On (₹)": ("रकमेवर (₹)", "रकम पर (₹)"),
    "A year": ("वार्षिक", "सालाना"),
    "Interest (₹)": ("व्याज (₹)", "ब्याज (₹)"),
    "How the interest comes about": ("व्याज कसे आकारले", "ब्याज कैसे लगा"),
}


def read_bill_paper(uow: SocietyUnitOfWork, invoice_id: uuid.UUID) -> Paper:
    return bill_paper(uow, read_invoice(uow, invoice_id))


def bill_paper(
    uow: SocietyUnitOfWork, found: InvoiceDetail, language: Language = Language.ENGLISH
) -> Paper:
    """The names of charges and what the society wrote stay as they were typed."""

    def say(text: str, **values: str) -> str:
        return translate(WORDS, language, text, **values)

    bill = found.shown.invoice
    payable = max(bill.total + bill.brought_forward, ZERO)
    sums = [Sum(say("This bill"), figure(bill.total), strong=True)]
    if bill.brought_forward:
        before = "Unpaid from before" if bill.brought_forward > 0 else "Paid in advance"
        sums += [
            Sum(say(before), figure(bill.brought_forward)),
            Sum(say("To be paid"), figure(payable), strong=True),
        ]
    charges = Table(
        (say("What for"), say("How it comes about"), say("Amount (₹)")),
        [
            (one.name, how_charged(one.inputs, language), figure(one.amount))
            if one.kind == "charge"
            else (say(one.name), "", figure(one.amount))
            for one in found.lines
        ],
        sums=sums,
    )
    notes = [Note(bill.payment_note, say("How to pay"))] if bill.payment_note else []
    if bill.kind == "replacement":
        notes.append(Note(say("It takes the place of a cancelled bill.")))
    return Paper(
        society=letterhead(uow, language),
        title=say(NAMES[bill.kind]),
        number=bill.number,
        dated=bill.bill_date,
        warning=say("This bill was cancelled.") if found.shown.state == "cancelled" else None,
        facts=[
            (say("Billed to"), bill.billed_to),
            (say("Flat"), bill.flat),
            (say("For"), span_name(bill.starts_on, bill.ends_on, language)),
            (say("Date"), day_name(bill.bill_date, language)),
        ],
        amount=Highlight(
            say("To be paid"),
            rupees(payable),
            say("by {day}", day=day_name(bill.due_on, language)) if payable else None,
        ),
        tables=[charges, *_tax(uow, bill, say), *_interest(found, language, say)],
        notes=notes,
        footer=say("Made by the program. It needs no signature."),
        language=language,
    )


def _tax(uow: SocietyUnitOfWork, bill: Invoice, say: Say) -> list[Table]:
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
            tuple(map(say, ("Tax", "Service code", "Taxed (₹)", "Rate", "Tax (₹)"))),
            [
                (say("Central GST"), line.service_code, taxable, half, figure(line.central)),
                (say("State GST"), line.service_code, taxable, half, figure(line.state)),
            ],
            figures=3,
            title=say("GST in this bill"),
        )
    ]


def _interest(found: InvoiceDetail, language: Language, say: Say) -> list[Table]:
    rows = []
    for one in found.interest:
        days = one.row.days
        if days.lower and days.upper:
            rows.append(
                (
                    one.reference or say(OLD_BOOKS),
                    from_to(
                        day_name(days.lower, language),
                        day_name(days.upper - ONE_DAY, language),
                        language,
                    ),
                    str((days.upper - days.lower).days),
                    figure(one.row.principal),
                    f"{plain(str(one.row.percent))}%",
                    figure(one.row.amount),
                )
            )
    if not rows:
        return []
    columns = tuple(map(say, ("Late bill", "For", "Days", "On (₹)", "A year", "Interest (₹)")))
    return [Table(columns, rows, figures=4, title=say("How the interest comes about"))]
