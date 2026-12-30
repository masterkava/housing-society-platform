"""What the use cases of this module share."""

import uuid
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict
from app.modules.accounting.domain.charts import SystemKey
from app.modules.accounting.domain.ledger import SubLedger, SubLedgerKind
from app.modules.accounting.infrastructure.tables import Account, FinancialYear, Fund, Period
from app.modules.audit.public import Change, record_audit

READ_JOURNAL = "accounting.journal.read"
PREPARE = "accounting.journal.create"
POST = "accounting.journal.post"
REVERSE = "accounting.journal.reverse"
ADJUST = "accounting.journal.adjust"
MANAGE_CHART = "accounting.chart.manage"
READ_PERIODS = "accounting.period.read"
PREPARE_CLOSE = "accounting.period.prepare"
CLOSE_PERIOD = "accounting.period.close"
CONFIRM_REOPENING = "accounting.period.confirm"


class BooksNotStarted(Conflict):
    code = "accounting.books_not_started"
    title = "The books of this society have not been started"


class SubLedgerNames(Protocol):
    """Names what a sub-ledger refers to. This module only knows ids."""

    kind: SubLedgerKind

    def __call__(
        self, uow: SocietyUnitOfWork, ids: Collection[uuid.UUID]
    ) -> Mapping[uuid.UUID, str]: ...


@dataclass(frozen=True)
class CheckResult:
    key: str
    ok: bool
    # Where it goes wrong: a number, a name or an amount.
    detail: str | None = None


class LedgerCheck(Protocol):
    """A check that another module adds, for example that open items agree with the ledger."""

    def __call__(self, uow: SocietyUnitOfWork) -> CheckResult: ...


class ClosingNote(Protocol):
    """What another module says about closing on that day. It warns, and never stops anybody."""

    def __call__(self, uow: SocietyUnitOfWork, until: date) -> CheckResult: ...


class Books:
    """All accounts and funds of the society. There are at most a few hundred."""

    def __init__(self, uow: SocietyUnitOfWork) -> None:
        accounts = uow.session.scalars(
            select(Account).where(Account.society_id == uow.society_id).order_by(Account.code)
        ).all()
        if not accounts:
            raise BooksNotStarted
        self.accounts = {row.id: row for row in accounts}
        funds = uow.session.scalars(
            select(Fund)
            .where(Fund.society_id == uow.society_id)
            .order_by(Fund.general.desc(), Fund.created_at, Fund.id)
        ).all()
        self.funds = {row.id: row for row in funds}
        self.system = {
            SystemKey(row.system_key): row for row in accounts if row.system_key is not None
        }
        self.fund_of_balance = {row.balance_account_id: row for row in funds}

    @property
    def general(self) -> Fund:
        return next(row for row in self.funds.values() if row.general)


def years_of(uow: SocietyUnitOfWork) -> list[FinancialYear]:
    """The latest first."""
    return list(
        uow.session.scalars(
            select(FinancialYear)
            .where(FinancialYear.society_id == uow.society_id)
            .order_by(FinancialYear.starts_on.desc())
        )
    )


def periods_of(uow: SocietyUnitOfWork, year_id: uuid.UUID) -> list[Period]:
    return list(
        uow.session.scalars(
            select(Period)
            .where(Period.society_id == uow.society_id, Period.year_id == year_id)
            .order_by(Period.number)
        )
    )


def year_of(uow: SocietyUnitOfWork, day: date) -> FinancialYear | None:
    return uow.session.scalar(
        select(FinancialYear).where(
            FinancialYear.society_id == uow.society_id,
            FinancialYear.starts_on <= day,
            FinancialYear.ends_on >= day,
        )
    )


def sub_ledger_of(kind: str | None, row_id: uuid.UUID | None) -> SubLedger | None:
    return SubLedger(SubLedgerKind(kind), row_id) if kind and row_id else None


def audit(
    uow: SocietyUnitOfWork,
    clock: Clock,
    what: str,
    table: str,
    object_id: uuid.UUID,
    changes: Mapping[str, str | Decimal | date | None] | None = None,
    reason: str | None = None,
) -> None:
    record_audit(
        uow,
        clock,
        action=f"accounting.{what}",
        object_type=f"accounting.{table}",
        object_id=object_id,
        changes={
            name: Change(None, None if value is None else str(value))
            for name, value in (changes or {}).items()
        },
        reason=reason,
    )
