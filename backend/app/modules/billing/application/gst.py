"""GST that the society charged its members, for whoever files the returns. Not tax advice."""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import and_, func, select

from app.core.database import SocietyUnitOfWork
from app.modules.accounting.public import ZERO
from app.modules.billing.application.accounts import show_accounts
from app.modules.billing.application.common import READ_ACCOUNTS, refuse
from app.modules.billing.infrastructure.tables import Invoice, Note, TaxLine, TaxMonth


@dataclass(frozen=True)
class GstSums:
    """A credit note lowers all of these."""

    taxable: Decimal = ZERO
    # Counted for the limit and not taxed. What does not count is in neither.
    exempt: Decimal = ZERO
    central: Decimal = ZERO
    state: Decimal = ZERO
    integrated: Decimal = ZERO

    @property
    def tax(self) -> Decimal:
        return self.central + self.state + self.integrated

    def __add__(self, other: GstSums) -> GstSums:
        return GstSums(
            self.taxable + other.taxable,
            self.exempt + other.exempt,
            self.central + other.central,
            self.state + other.state,
            self.integrated + other.integrated,
        )


@dataclass(frozen=True)
class GstDocument:
    # `invoice`, `debit_note` or `credit_note`.
    kind: str
    id: uuid.UUID
    number: str
    on: date
    flat: str | None
    member: str
    service_code: str
    rate: Decimal
    sums: GstSums


@dataclass(frozen=True)
class GstMonth:
    # The first day of the month of the documents.
    month: date
    sums: GstSums


@dataclass(frozen=True)
class GstCharged:
    documents: Sequence[GstDocument]
    months: Sequence[GstMonth]
    total: GstSums


def gst_charged(uow: SocietyUnitOfWork, start: date, end: date) -> GstCharged:
    """By the date of the bill or note, which is the date in the ledger."""
    uow.authorise(READ_ACCOUNTS)
    if start > end:
        raise refuse("query.start", "after_end", "Choose an earlier day")
    documents = sorted([*_of_bills(uow, start, end), *_of_notes(uow, start, end)], key=_order)
    by_month: dict[date, GstSums] = defaultdict(GstSums)
    for one in documents:
        by_month[one.on.replace(day=1)] += one.sums
    return GstCharged(
        documents,
        [GstMonth(month, sums) for month, sums in sorted(by_month.items())],
        sum((one.sums for one in documents), GstSums()),
    )


def _order(one: GstDocument) -> tuple[date, str, str]:
    return one.on, one.kind, one.number


# A bill can count more than it taxes, if only the part above the limit is taxed. And a later bill
# or note can tax what an earlier one left exempt, which is then below zero. The
# months of a document hold both, with their sign.
_BY_DOCUMENT = (
    select(
        TaxMonth.society_id,
        TaxMonth.document_id,
        func.sum(TaxMonth.counted - TaxMonth.taxed).label("exempt"),
    )
    .group_by(TaxMonth.society_id, TaxMonth.document_id)
    .subquery()
)


def _sums(line: TaxLine, exempt: Decimal) -> GstSums:
    sign = -1 if line.document_type == "credit_note" else 1
    return GstSums(
        sign * line.taxable if line.treatment == "taxed" else ZERO,
        exempt,
        sign * line.central,
        sign * line.state,
        sign * line.integrated,
    )


def _of_bills(uow: SocietyUnitOfWork, start: date, end: date) -> list[GstDocument]:
    rows = uow.session.execute(
        select(Invoice, TaxLine, _BY_DOCUMENT.c.exempt)
        .join(
            TaxLine,
            and_(TaxLine.society_id == Invoice.society_id, TaxLine.document_id == Invoice.id),
        )
        .join(
            _BY_DOCUMENT,
            and_(
                _BY_DOCUMENT.c.society_id == Invoice.society_id,
                _BY_DOCUMENT.c.document_id == Invoice.id,
            ),
        )
        .where(Invoice.society_id == uow.society_id, Invoice.bill_date.between(start, end))
    )
    return [
        GstDocument(
            "invoice",
            bill.id,
            bill.number,
            bill.bill_date,
            bill.flat,
            bill.billed_to,
            line.service_code,
            line.rate,
            _sums(line, exempt),
        )
        for bill, line, exempt in rows
    ]


def _of_notes(uow: SocietyUnitOfWork, start: date, end: date) -> list[GstDocument]:
    rows = uow.session.execute(
        select(Note, TaxLine, _BY_DOCUMENT.c.exempt)
        .join(TaxLine, and_(TaxLine.society_id == Note.society_id, TaxLine.document_id == Note.id))
        .join(
            _BY_DOCUMENT,
            and_(
                _BY_DOCUMENT.c.society_id == Note.society_id,
                _BY_DOCUMENT.c.document_id == Note.id,
            ),
        )
        .where(Note.society_id == uow.society_id, Note.note_date.between(start, end))
    ).all()
    accounts = {
        one.account.id: one for one in show_accounts(uow, {row[0].account_id for row in rows})
    }
    return [
        GstDocument(
            note.kind,
            note.id,
            note.number,
            note.note_date,
            accounts[note.account_id].flat,
            accounts[note.account_id].party,
            line.service_code,
            line.rate,
            _sums(line, exempt),
        )
        for note, line, exempt in rows
    ]
