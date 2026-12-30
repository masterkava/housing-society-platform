"""Bills and notes as they were given, the statement of an account, and how old dues are."""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import and_, func, select

from app.core.database import SocietyUnitOfWork
from app.core.paging import id_from_cursor
from app.core.records import get_row
from app.modules.accounting.public import ZERO
from app.modules.billing.application.accounts import AccountShown, show_accounts
from app.modules.billing.application.common import READ_ACCOUNTS
from app.modules.billing.application.owed import dues_of
from app.modules.billing.infrastructure.tables import (
    Advance,
    Credit,
    InterestCharge,
    Invoice,
    InvoiceLine,
    Note,
    NoteLine,
    OpenItem,
    OpenItemComponent,
    ReceivableAccount,
)
from app.shared.pagination import Page, encode_cursor

# Bills


@dataclass(frozen=True)
class InvoiceShown:
    invoice: Invoice
    # `unpaid`, `part_paid`, `paid` or `cancelled`.
    state: str
    unpaid: Decimal


def list_invoices(
    uow: SocietyUnitOfWork,
    *,
    account_id: uuid.UUID | None = None,
    run_id: uuid.UUID | None = None,
    cursor: str | None = None,
    limit: int = 50,
) -> Page[InvoiceShown]:
    """The latest first."""
    uow.authorise(READ_ACCOUNTS)
    query = select(Invoice).where(Invoice.society_id == uow.society_id)
    if account_id:
        query = query.where(Invoice.account_id == account_id)
    if run_id:
        query = query.where(Invoice.run_id == run_id)
    if cursor:
        query = query.where(Invoice.id < id_from_cursor(cursor))
    rows = uow.session.scalars(query.order_by(Invoice.id.desc()).limit(limit + 1)).all()
    shown = rows[:limit]
    return Page(with_state(uow, shown), encode_cursor(shown[-1].id) if len(rows) > limit else None)


def with_state(uow: SocietyUnitOfWork, rows: Sequence[Invoice]) -> list[InvoiceShown]:
    """What became of each bill. This is worked out, because a bill never changes."""
    by_id = {row.id: row for row in rows}
    unpaid: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for due in dues_of(uow, {row.account_id for row in rows}, only_unpaid=True):
        unpaid[due.item.source_id] += due.unpaid
    cancelled = set(
        uow.session.scalars(
            select(OpenItem.source_id)
            .join(Note, and_(Note.society_id == OpenItem.society_id, Note.item_id == OpenItem.id))
            .where(
                OpenItem.society_id == uow.society_id,
                OpenItem.source_id.in_(by_id.keys()),
                Note.cause == "cancellation",
            )
        )
    )

    def state(row: Invoice) -> str:
        if row.id in cancelled:
            return "cancelled"
        if not unpaid[row.id]:
            return "paid"
        return "unpaid" if unpaid[row.id] == row.total else "part_paid"

    return [InvoiceShown(row, state(row), unpaid[row.id]) for row in rows]


@dataclass(frozen=True)
class InterestDetail:
    reference: str | None
    row: InterestCharge


@dataclass(frozen=True)
class InvoiceDetail:
    shown: InvoiceShown
    lines: Sequence[InvoiceLine]
    # How the interest on it came about.
    interest: Sequence[InterestDetail]


def read_invoice(uow: SocietyUnitOfWork, invoice_id: uuid.UUID) -> InvoiceDetail:
    uow.authorise(READ_ACCOUNTS)
    return invoice_detail(uow, get_row(uow, Invoice, invoice_id))


def invoice_detail(uow: SocietyUnitOfWork, invoice: Invoice) -> InvoiceDetail:
    lines = uow.session.scalars(
        select(InvoiceLine)
        .where(InvoiceLine.society_id == uow.society_id, InvoiceLine.invoice_id == invoice.id)
        .order_by(InvoiceLine.position)
    ).all()
    charged_as = [line.component_id for line in lines if line.kind == "interest"]
    interest = uow.session.execute(
        select(OpenItem.reference, InterestCharge)
        .join(
            OpenItemComponent,
            and_(
                OpenItemComponent.society_id == InterestCharge.society_id,
                OpenItemComponent.id == InterestCharge.component_id,
            ),
        )
        .join(
            OpenItem,
            and_(
                OpenItem.society_id == OpenItemComponent.society_id,
                OpenItem.id == OpenItemComponent.item_id,
            ),
        )
        .where(
            InterestCharge.society_id == uow.society_id,
            InterestCharge.charged_as.in_(charged_as),
            InterestCharge.released_at.is_(None),
        )
        .order_by(func.lower(InterestCharge.days), OpenItem.due_on, InterestCharge.id)
    )
    (shown,) = with_state(uow, [invoice])
    return InvoiceDetail(shown, lines, [InterestDetail(ref, row) for ref, row in interest])


# Notes


@dataclass(frozen=True)
class NoteDetail:
    note: Note
    lines: Sequence[NoteLine]


def read_note(uow: SocietyUnitOfWork, note_id: uuid.UUID) -> NoteDetail:
    uow.authorise(READ_ACCOUNTS)
    return note_detail(uow, get_row(uow, Note, note_id))


def note_detail(uow: SocietyUnitOfWork, note: Note) -> NoteDetail:
    lines = uow.session.scalars(
        select(NoteLine)
        .where(NoteLine.society_id == uow.society_id, NoteLine.note_id == note.id)
        .order_by(NoteLine.position)
    ).all()
    return NoteDetail(note, lines)


# Statement


@dataclass(frozen=True)
class StatementRow:
    on: date
    # What it was: a kind of due or credit. `source_id` is the document.
    kind: str
    source_id: uuid.UUID
    reference: str | None
    # Above zero it adds to what is owed.
    amount: Decimal
    balance: Decimal


@dataclass(frozen=True)
class Statement:
    account: AccountShown
    start: date
    end: date
    opening: Decimal
    rows: Sequence[StatementRow]
    closing: Decimal


def read_statement(
    uow: SocietyUnitOfWork, account_id: uuid.UUID, start: date, end: date
) -> Statement:
    uow.authorise(READ_ACCOUNTS)
    return statement_of(uow, get_row(uow, ReceivableAccount, account_id), start, end)


def statement_of(
    uow: SocietyUnitOfWork, account: ReceivableAccount, start: date, end: date
) -> Statement:
    """A balance below zero is money that the society owes the member.

    Using an advance is left out: it moves money between two pockets of the same account.
    """
    found: list[tuple[date, uuid.UUID, str, uuid.UUID, str | None, Decimal]] = []
    for item in uow.session.scalars(
        select(OpenItem).where(
            OpenItem.society_id == uow.society_id, OpenItem.account_id == account.id
        )
    ):
        day = item.entered_on or account.opened_on
        found.append((day, item.id, item.source_type, item.source_id, item.reference, item.total))
    for credit in uow.session.scalars(
        select(Credit).where(
            Credit.society_id == uow.society_id,
            Credit.account_id == account.id,
            Credit.source_type != "advance",
        )
    ):
        kind = f"{credit.source_type}_reversed" if credit.reverses_id else credit.source_type
        kind = "transfer_out" if kind == "transfer" else kind
        found.append(
            (credit.entered_on, credit.id, kind, credit.source_id, credit.reference, -credit.amount)
        )
    for advance in uow.session.scalars(
        select(Advance).where(
            Advance.society_id == uow.society_id,
            Advance.account_id == account.id,
            Advance.credit_id.is_(None),
        )
    ):
        day = advance.entered_on or account.opened_on
        found.append(
            (
                day,
                advance.id,
                "opening_advance",
                advance.source_id,
                advance.reference,
                -advance.amount,
            )
        )
    opening = sum((amount for day, *_, amount in found if day < start), ZERO)
    balance, rows = opening, []
    # Ids grow with time, so they keep the order in which things were entered.
    for day, _, kind, source_id, reference, amount in sorted(found, key=lambda one: one[:2]):
        if start <= day <= end:
            balance += amount
            rows.append(StatementRow(day, kind, source_id, reference, amount, balance))
    (shown,) = show_accounts(uow, [account.id])
    return Statement(shown, start, end, opening, rows, balance)


# How old dues are

# The last day of each group, in days after the due date.
AGES = (0, 30, 60, 90)


@dataclass(frozen=True)
class AgeingRow:
    account: AccountShown
    # Not due yet, then up to 30, 60 and 90 days late, then later than that.
    amounts: Sequence[Decimal]

    @property
    def total(self) -> Decimal:
        return sum(self.amounts, ZERO)


@dataclass(frozen=True)
class Ageing:
    as_of: date
    rows: Sequence[AgeingRow]
    totals: Sequence[Decimal]


def read_ageing(uow: SocietyUnitOfWork, as_of: date) -> Ageing:
    """What was unpaid at the end of a day, by how long it had been due. Only who owed something."""
    uow.authorise(READ_ACCOUNTS)
    ids = uow.session.scalars(
        select(ReceivableAccount.id).where(ReceivableAccount.society_id == uow.society_id)
    ).all()
    amounts: dict[uuid.UUID, list[Decimal]] = {}
    for due in dues_of(uow, ids, as_of=as_of, only_unpaid=True):
        late = (as_of - due.item.original_due_on).days
        group = sum(late > limit for limit in AGES)
        of_account = amounts.setdefault(due.item.account_id, [ZERO] * (len(AGES) + 1))
        of_account[group] += due.unpaid
    rows = [
        AgeingRow(shown, amounts[shown.account.id]) for shown in show_accounts(uow, amounts.keys())
    ]
    totals = [sum((row.amounts[at] for row in rows), ZERO) for at in range(len(AGES) + 1)]
    return Ageing(as_of, rows, totals)
