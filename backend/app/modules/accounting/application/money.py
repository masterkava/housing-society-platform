"""What moved on one cash or bank account, as the bank would see it."""

import uuid
from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import Select, and_, func, select

from app.core.database import SocietyUnitOfWork
from app.modules.accounting.domain.ledger import ZERO, EntryType
from app.modules.accounting.infrastructure.tables import JournalEntry, JournalLine, Voucher


@dataclass(frozen=True)
class MoneyItem:
    """One movement. An entry that shares one payment among funds has a line for each fund, and is
    one movement. An entry with two lines for the same fund was written to mean two."""

    # The first of its lines, which also names it.
    id: uuid.UUID
    # Each line with what it adds to the account. Below zero is money that went out.
    lines: Sequence[tuple[uuid.UUID, Decimal]]
    on: date
    amount: Decimal
    entry_id: uuid.UUID
    number: str
    narration: str
    reference: str | None
    source_type: str
    source_id: uuid.UUID
    reverses_id: uuid.UUID | None
    # The balance that was brought from the old books.
    opening: bool


def money_items(
    uow: SocietyUnitOfWork,
    account_id: uuid.UUID,
    *,
    until: date | None = None,
    among: Select[uuid.UUID] | None = None,
    outside: Select[uuid.UUID] | None = None,
) -> list[MoneyItem]:
    """The oldest first. `among` and `outside` select ids of journal lines."""
    mine = [JournalLine.society_id == uow.society_id, JournalLine.account_id == account_id]
    if until is not None:
        mine.append(JournalLine.entry_date <= until)
    lines = (
        select(
            JournalLine.id,
            JournalLine.entry_id,
            JournalLine.position,
            (JournalLine.debit - JournalLine.credit).label("amount"),
            func.count()
            .over(partition_by=(JournalLine.entry_id, JournalLine.fund_id))
            .label("of_fund"),
        )
        .where(*mine)
        .subquery()
    )
    query = (
        select(lines.c.id, lines.c.amount, lines.c.of_fund, JournalEntry)
        .join(
            JournalEntry,
            and_(JournalEntry.society_id == uow.society_id, JournalEntry.id == lines.c.entry_id),
        )
        .order_by(JournalEntry.entry_date, JournalEntry.id, lines.c.position)
    )
    if among is not None:
        query = query.where(lines.c.id.in_(among))
    if outside is not None:
        query = query.where(lines.c.id.not_in(outside))
    entries: dict[uuid.UUID, JournalEntry] = {}
    parts: dict[uuid.UUID, list[tuple[uuid.UUID, Decimal]]] = defaultdict(list)
    several: set[uuid.UUID] = set()
    for line_id, amount, of_fund, entry in uow.session.execute(query):
        entries[entry.id] = entry
        parts[entry.id].append((line_id, amount))
        if of_fund > 1:
            several.add(entry.id)
    found = []
    for entry_id, entry in entries.items():
        whole = parts[entry_id]
        for own in [[one] for one in whole] if entry_id in several else [whole]:
            total = sum((amount for _, amount in own), ZERO)
            # Money that only changes its fund never leaves the account.
            if total != 0:
                found.append(_item(entry, own, total))
    return found


def _item(
    entry: JournalEntry, lines: Sequence[tuple[uuid.UUID, Decimal]], total: Decimal
) -> MoneyItem:
    return MoneyItem(
        id=lines[0][0],
        lines=lines,
        on=entry.entry_date,
        amount=total,
        entry_id=entry.id,
        number=entry.number,
        narration=entry.narration,
        reference=entry.reference,
        source_type=entry.source_type,
        source_id=entry.source_id,
        reverses_id=entry.reverses_id,
        opening=entry.entry_type == EntryType.OPENING,
    )


def money_balance(uow: SocietyUnitOfWork, account_id: uuid.UUID, until: date) -> Decimal:
    """Debit less credit, with that day."""
    return uow.session.scalar(
        select(func.coalesce(func.sum(JournalLine.debit - JournalLine.credit), ZERO)).where(
            JournalLine.society_id == uow.society_id,
            JournalLine.account_id == account_id,
            JournalLine.entry_date <= until,
        )
    ) or Decimal("0.00")


def voucher_states(
    uow: SocietyUnitOfWork, voucher_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, str]:
    rows = uow.session.execute(
        select(Voucher.id, Voucher.status).where(
            Voucher.society_id == uow.society_id, Voucher.id.in_(voucher_ids)
        )
    )
    return {row.id: row.status for row in rows}
