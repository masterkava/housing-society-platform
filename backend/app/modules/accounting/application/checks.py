"""Checks the books against the rules that must always hold (FINANCIAL_ARCHITECTURE section 14).

The database refuses what would break them. These find out if something got past it, for example a
change by somebody with more rights than the application has.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy import and_, func, or_, select

from app.core.database import SocietyUnitOfWork
from app.modules.accounting.application.balances import balances
from app.modules.accounting.application.common import (
    READ_JOURNAL,
    Books,
    CheckResult,
    LedgerCheck,
    sub_ledger_of,
)
from app.modules.accounting.domain.charts import SystemKey
from app.modules.accounting.domain.ledger import ZERO, Line, digest, line_facts
from app.modules.accounting.infrastructure.tables import (
    Account,
    Fund,
    JournalEntry,
    JournalLine,
    Period,
    PeriodSnapshot,
    PeriodSnapshotBalance,
)


def check_books(uow: SocietyUnitOfWork, more: Sequence[LedgerCheck]) -> list[CheckResult]:
    uow.authorise(READ_JOURNAL)
    return run_checks(uow, more)


def run_checks(uow: SocietyUnitOfWork, more: Sequence[LedgerCheck]) -> list[CheckResult]:
    books = Books(uow)
    return [
        _entries_balance(uow),
        _trial_balance_is_zero(uow),
        _lines_fit_accounts(uow),
        _funds_owe_nothing(uow, books),
        _numbers_are_complete(uow),
        _closed_periods_are_untouched(uow),
        *(check(uow) for check in more),
    ]


def _entries_balance(uow: SocietyUnitOfWork) -> CheckResult:
    """In total, within each fund, and as the entry itself states."""
    lines = JournalLine
    entry_wrong = (
        select(JournalEntry.number)
        .outerjoin(
            lines,
            and_(lines.society_id == JournalEntry.society_id, lines.entry_id == JournalEntry.id),
        )
        .where(JournalEntry.society_id == uow.society_id)
        .group_by(JournalEntry.id, JournalEntry.number)
        .having(
            or_(
                func.count(lines.id) != JournalEntry.line_count,
                func.coalesce(func.sum(lines.debit), 0) != JournalEntry.total,
                func.coalesce(func.sum(lines.credit), 0) != JournalEntry.total,
            )
        )
    )
    fund_wrong = (
        select(JournalEntry.number)
        .join(
            lines,
            and_(lines.society_id == JournalEntry.society_id, lines.entry_id == JournalEntry.id),
        )
        .where(JournalEntry.society_id == uow.society_id)
        .group_by(JournalEntry.id, JournalEntry.number, lines.fund_id)
        .having(func.sum(lines.debit) != func.sum(lines.credit))
    )
    found = uow.session.scalar(entry_wrong.limit(1)) or uow.session.scalar(fund_wrong.limit(1))
    return CheckResult("entries_balance", found is None, found)


def _trial_balance_is_zero(uow: SocietyUnitOfWork) -> CheckResult:
    difference = sum((moved.net for moved in balances(uow).values()), ZERO)
    return CheckResult("trial_balance", difference == 0, str(difference) if difference else None)


def _lines_fit_accounts(uow: SocietyUnitOfWork) -> CheckResult:
    """Control accounts have a sub-ledger on every line, and funds keep to their own balance."""
    found = uow.session.scalar(
        select(Account.code)
        .join(
            JournalLine,
            and_(
                JournalLine.society_id == Account.society_id, JournalLine.account_id == Account.id
            ),
        )
        .outerjoin(
            Fund,
            and_(Fund.society_id == Account.society_id, Fund.balance_account_id == Account.id),
        )
        .where(
            Account.society_id == uow.society_id,
            or_(
                JournalLine.sub_ledger_kind.is_distinct_from(Account.control),
                Fund.id != JournalLine.fund_id,
            ),
        )
        .limit(1)
    )
    return CheckResult("sub_ledgers", found is None, found)


def _funds_owe_nothing(uow: SocietyUnitOfWork, books: Books) -> CheckResult:
    """What funds owe each other adds up to nothing for the society."""
    inter_fund = books.system[SystemKey.INTER_FUND].id
    net = sum(
        (moved.net for (account, _), moved in balances(uow).items() if account == inter_fund), ZERO
    )
    return CheckResult("inter_fund", net == 0, str(net) if net else None)


def _numbers_are_complete(uow: SocietyUnitOfWork) -> CheckResult:
    found = uow.session.scalar(
        select(func.min(JournalEntry.number))
        .where(JournalEntry.society_id == uow.society_id)
        .group_by(JournalEntry.year_id)
        .having(func.max(JournalEntry.serial) != func.count())
    )
    return CheckResult("numbers", found is None, found)


@dataclass(frozen=True)
class PeriodContent:
    entry_count: int
    digest: str


def content_of(uow: SocietyUnitOfWork, period: Period) -> PeriodContent:
    """A digest of everything in the period, in the order of the numbers."""
    entries = uow.session.scalars(
        select(JournalEntry)
        .where(JournalEntry.society_id == uow.society_id, JournalEntry.period_id == period.id)
        .order_by(JournalEntry.serial)
    ).all()
    lines = defaultdict(list)
    for row in uow.session.scalars(
        select(JournalLine)
        .join(
            JournalEntry,
            and_(
                JournalEntry.society_id == JournalLine.society_id,
                JournalEntry.id == JournalLine.entry_id,
            ),
        )
        .where(JournalLine.society_id == uow.society_id, JournalEntry.period_id == period.id)
        .order_by(JournalLine.position)
    ):
        lines[row.entry_id].append(row)
    return PeriodContent(
        len(entries), digest([[*_facts(entry), _line_facts(lines[entry.id])] for entry in entries])
    )


def _facts(entry: JournalEntry) -> list[str | None]:
    values = (
        entry.id,
        entry.number,
        entry.entry_type,
        entry.entry_date,
        entry.narration,
        entry.reference,
        entry.reason,
        entry.posting_key,
        entry.reverses_id,
        entry.prepared_by,
        entry.posted_by,
        int(entry.posted_at.timestamp() * 1_000_000),
    )
    return [None if value is None else str(value) for value in values]


def _line_facts(rows: Iterable[JournalLine]) -> list[list[str | None]]:
    return [
        [
            str(row.position),
            *line_facts(
                Line(
                    row.account_id,
                    row.fund_id,
                    row.debit,
                    row.credit,
                    sub_ledger_of(row.sub_ledger_kind, row.sub_ledger_id),
                    row.cost_centre_id,
                )
            ),
        ]
        for row in rows
    ]


def _closed_periods_are_untouched(uow: SocietyUnitOfWork) -> CheckResult:
    """Compares each closed period with what was written down when it closed."""
    rows = uow.session.execute(
        select(Period, PeriodSnapshot)
        .join(
            PeriodSnapshot,
            and_(
                PeriodSnapshot.society_id == Period.society_id,
                PeriodSnapshot.period_id == Period.id,
                PeriodSnapshot.superseded_at.is_(None),
            ),
            isouter=True,
        )
        .where(Period.society_id == uow.society_id, Period.status == "closed")
        .order_by(Period.starts_on, Period.number)
    ).all()
    for period, snapshot in rows:
        if snapshot is None or not _is_untouched(uow, period, snapshot):
            return CheckResult("closed_periods", False, str(period.starts_on))
    return CheckResult("closed_periods", True)


def _is_untouched(uow: SocietyUnitOfWork, period: Period, snapshot: PeriodSnapshot) -> bool:
    if content_of(uow, period) != PeriodContent(snapshot.entry_count, snapshot.digest):
        return False
    kept = {
        (row.account_id, row.fund_id): (row.debit, row.credit)
        for row in uow.session.scalars(
            select(PeriodSnapshotBalance).where(
                PeriodSnapshotBalance.society_id == uow.society_id,
                PeriodSnapshotBalance.snapshot_id == snapshot.id,
            )
        )
    }
    now = {
        key: (moved.debit, moved.credit)
        for key, moved in balances(uow, period_id=period.id).items()
    }
    return kept == now
