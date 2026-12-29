"""Sums of posted lines. Every report and every check starts from these."""

import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import and_, func, select

from app.core.database import SocietyUnitOfWork
from app.modules.accounting.domain.ledger import ZERO, EntryType
from app.modules.accounting.infrastructure.tables import JournalEntry, JournalLine


@dataclass(frozen=True)
class Moved:
    debit: Decimal = ZERO
    credit: Decimal = ZERO

    @property
    def net(self) -> Decimal:
        return self.debit - self.credit


def balances_of_control(
    uow: SocietyUnitOfWork, account_id: uuid.UUID
) -> dict[tuple[uuid.UUID, uuid.UUID], Decimal]:
    """Debit less credit by sub-ledger and fund, leaving out what is settled."""
    net = func.sum(JournalLine.debit - JournalLine.credit)
    rows = uow.session.execute(
        select(JournalLine.sub_ledger_id, JournalLine.fund_id, net)
        .where(JournalLine.society_id == uow.society_id, JournalLine.account_id == account_id)
        .group_by(JournalLine.sub_ledger_id, JournalLine.fund_id)
        .having(net != 0)
    )
    return {(of, fund): amount for of, fund, amount in rows if of is not None}


def balances(
    uow: SocietyUnitOfWork,
    *,
    since: date | None = None,
    until: date | None = None,
    period_id: uuid.UUID | None = None,
    year_id: uuid.UUID | None = None,
    only: Collection[EntryType] = (),
    without: Collection[EntryType] = (),
    fund_id: uuid.UUID | None = None,
) -> dict[tuple[uuid.UUID, uuid.UUID], Moved]:
    """By account and fund. Both days are included."""
    conditions = []
    if since is not None:
        conditions.append(JournalLine.entry_date >= since)
    if until is not None:
        conditions.append(JournalLine.entry_date <= until)
    if period_id is not None:
        conditions.append(JournalEntry.period_id == period_id)
    if year_id is not None:
        conditions.append(JournalEntry.year_id == year_id)
    if only:
        conditions.append(JournalEntry.entry_type.in_(only))
    if without:
        conditions.append(JournalEntry.entry_type.not_in(without))
    if fund_id is not None:
        conditions.append(JournalLine.fund_id == fund_id)
    rows = uow.session.execute(
        select(
            JournalLine.account_id,
            JournalLine.fund_id,
            func.sum(JournalLine.debit),
            func.sum(JournalLine.credit),
        )
        .join(
            JournalEntry,
            and_(
                JournalEntry.society_id == JournalLine.society_id,
                JournalEntry.id == JournalLine.entry_id,
            ),
        )
        .where(JournalLine.society_id == uow.society_id, *conditions)
        .group_by(JournalLine.account_id, JournalLine.fund_id)
    )
    return {(account, fund): Moved(debit, credit) for account, fund, debit, credit in rows}
