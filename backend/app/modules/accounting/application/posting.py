"""The only code that writes to the journal (guideline 3 of section 2).

It runs inside the transaction of the document that causes the entry, so both exist or neither.
"""

import enum
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid
from app.core.logging import get_logger
from app.modules.accounting.application.common import ADJUST, Books, audit, sub_ledger_of
from app.modules.accounting.domain.charts import SystemKey
from app.modules.accounting.domain.ledger import (
    ZERO,
    EntryType,
    Line,
    PeriodStatus,
    Unbalanced,
    digest,
    line_facts,
    settle_between_funds,
    totals,
)
from app.modules.accounting.infrastructure.tables import (
    FinancialYear,
    JournalEntry,
    JournalLine,
    NumberSeries,
    Period,
)
from app.shared.identifiers import new_id

log = get_logger(__name__)

IN_ADJUSTMENT_PERIOD = frozenset({EntryType.AUDIT_ADJUSTMENT, EntryType.CLOSING})


class PeriodNotOpen(Conflict):
    code = "accounting.period_not_open"
    title = "The month of this date is not open"


class PostingKeyReused(Conflict):
    code = "accounting.posting_key_reused"
    title = "This was already posted with other amounts"


class NotBalanced(Conflict):
    code = "accounting.not_balanced"
    title = "Debits and credits differ"


@dataclass(frozen=True)
class Posting:
    entry_type: EntryType
    entry_date: date
    narration: str
    lines: Sequence[Line]
    # Together these make a second request return the first entry.
    source_type: str
    source_id: uuid.UUID
    purpose: str
    prepared_by: uuid.UUID | None
    reference: str | None = None
    reason: str | None = None
    reverses_id: uuid.UUID | None = None

    @property
    def key(self) -> str:
        return f"{self.source_type}/{self.source_id}/{self.purpose}"


def post(uow: SocietyUnitOfWork, clock: Clock, new: Posting) -> JournalEntry:
    """The caller has checked its own permission, and that the lines make sense.

    What one fund then owes another is added here. The database checks the result once more.
    """
    uow.lock(f"posting:{new.key}")
    books = Books(uow)
    try:
        lines = settle_between_funds(new.lines, books.system[SystemKey.INTER_FUND].id)
    except Unbalanced as error:
        raise NotBalanced from error
    fingerprint = digest(new.entry_type, new.entry_date, [line_facts(line) for line in lines])
    before = uow.session.scalar(
        select(JournalEntry).where(
            JournalEntry.society_id == uow.society_id, JournalEntry.posting_key == new.key
        )
    )
    if before is not None:
        if before.fingerprint == fingerprint:
            return before
        log.error("posting_key_reused", entry_id=before.id)
        raise PostingKeyReused
    adjustment = new.entry_type in IN_ADJUSTMENT_PERIOD
    period = open_period_for(uow, new.entry_date, adjustment=adjustment, reason=new.reason)
    serial, number = _next_number(uow, period.year_id, "journal")
    entry = JournalEntry(
        id=new_id(),
        society_id=uow.society_id,
        year_id=period.year_id,
        period_id=period.id,
        serial=serial,
        number=number,
        entry_type=new.entry_type,
        entry_date=new.entry_date,
        narration=new.narration,
        reference=new.reference,
        reason=new.reason,
        source_type=new.source_type,
        source_id=new.source_id,
        posting_key=new.key,
        fingerprint=fingerprint,
        reverses_id=new.reverses_id,
        line_count=len(lines),
        total=totals(lines)[0],
        prepared_by=new.prepared_by,
        posted_by=uow.context.actor.user_id,
        posted_at=clock.now(),
    )
    uow.session.add(entry)
    uow.session.flush()
    uow.session.execute(
        insert(JournalLine),
        [
            {
                "id": new_id(),
                "society_id": uow.society_id,
                "entry_id": entry.id,
                "entry_date": new.entry_date,
                "position": position,
                "account_id": line.account_id,
                "fund_id": line.fund_id,
                "debit": line.debit,
                "credit": line.credit,
                "sub_ledger_kind": line.sub_ledger.kind if line.sub_ledger else None,
                "sub_ledger_id": line.sub_ledger.id if line.sub_ledger else None,
                "cost_centre_id": line.cost_centre_id,
            }
            for position, line in enumerate(lines, 1)
        ],
    )
    audit(
        uow,
        clock,
        "entry.posted",
        "journal_entry",
        entry.id,
        {"number": number, "type": new.entry_type, "date": new.entry_date, "total": entry.total},
        reason=new.reason,
    )
    return entry


def find_period(uow: SocietyUnitOfWork, day: date, *, adjustment: bool) -> Period | None:
    return uow.session.scalar(
        select(Period).where(
            Period.society_id == uow.society_id,
            Period.kind == ("adjustment" if adjustment else "month"),
            Period.starts_on <= day,
            Period.ends_on >= day,
        )
    )


def open_period_for(
    uow: SocietyUnitOfWork, day: date, *, adjustment: bool, reason: str | None
) -> Period:
    """Holds a shared lock, so that nobody closes the period while this transaction posts."""
    found = find_period(uow, day, adjustment=adjustment)
    if found is None:
        raise PeriodNotOpen
    period = uow.session.scalars(
        select(Period)
        .where(Period.society_id == uow.society_id, Period.id == found.id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    ).one()
    if period.status == PeriodStatus.SOFT_CLOSED:
        uow.authorise(ADJUST)
        if not reason:
            raise Invalid(fields=[FieldError("body.reason", "reason_needed", "Say why")])
    elif period.status != PeriodStatus.OPEN:
        raise PeriodNotOpen
    return period


class DocumentKind(enum.StrEnum):
    """Documents with a number series of their own. The value is what the series is called."""

    BILL = "bill"
    DEBIT_NOTE = "debit_note"
    CREDIT_NOTE = "credit_note"
    RECEIPT = "receipt"
    VENDOR_BILL = "vendor_bill"
    VENDOR_CREDIT_NOTE = "vendor_credit_note"
    PAYMENT_VOUCHER = "payment_voucher"


# With the year and five digits this is 16 characters, the most that a tax document may have.
_PREFIXES = {
    "journal": "JV",
    DocumentKind.BILL: "BL",
    DocumentKind.DEBIT_NOTE: "DN",
    DocumentKind.CREDIT_NOTE: "CN",
    DocumentKind.RECEIPT: "RC",
    DocumentKind.VENDOR_BILL: "VB",
    DocumentKind.VENDOR_CREDIT_NOTE: "VC",
    DocumentKind.PAYMENT_VOUCHER: "PV",
}


@dataclass(frozen=True)
class DocumentNumber:
    year_id: uuid.UUID
    serial: int
    text: str


def number_document(uow: SocietyUnitOfWork, kind: DocumentKind, day: date) -> DocumentNumber:
    """The next number of the financial year of that day."""
    period = find_period(uow, day, adjustment=False)
    if period is None:
        raise PeriodNotOpen
    return DocumentNumber(period.year_id, *_next_number(uow, period.year_id, kind))


def first_open_day(uow: SocietyUnitOfWork, day: date) -> date:
    """That day, or the first later one in an open month. Money that is reported late is entered
    there, and keeps the day on which it was paid beside it."""
    found = uow.session.scalar(
        select(Period.starts_on)
        .where(
            Period.society_id == uow.society_id,
            Period.kind == "month",
            Period.status == PeriodStatus.OPEN,
            Period.ends_on >= day,
        )
        .order_by(Period.starts_on)
        .limit(1)
    )
    if found is None:
        raise PeriodNotOpen
    return max(found, day)


def _next_number(uow: SocietyUnitOfWork, year_id: uuid.UUID, kind: str) -> tuple[int, str]:
    """The row stays locked until the transaction ends, so a number is never lost or skipped."""
    statement = insert(NumberSeries).values(
        id=new_id(), society_id=uow.society_id, year_id=year_id, kind=kind, last_number=1
    )
    serial = uow.session.scalars(
        statement.on_conflict_do_update(
            index_elements=["society_id", "year_id", "kind"],
            set_={"last_number": NumberSeries.last_number + 1},
        ).returning(NumberSeries.last_number)
    ).one()
    label = uow.session.scalars(
        select(FinancialYear.label).where(
            FinancialYear.society_id == uow.society_id, FinancialYear.id == year_id
        )
    ).one()
    return serial, f"{_PREFIXES[kind]}/{label}/{serial:05}"


def lines_of(uow: SocietyUnitOfWork, entry_id: uuid.UUID) -> list[Line]:
    rows = uow.session.scalars(
        select(JournalLine)
        .where(JournalLine.society_id == uow.society_id, JournalLine.entry_id == entry_id)
        .order_by(JournalLine.position)
    )
    return [
        Line(
            row.account_id,
            row.fund_id,
            row.debit or ZERO,
            row.credit or ZERO,
            sub_ledger_of(row.sub_ledger_kind, row.sub_ledger_id),
            row.cost_centre_id,
        )
        for row in rows
    ]
