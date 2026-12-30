"""What the use cases of this module share."""

import uuid
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid
from app.modules.accounting.public import (
    AccountType,
    Books,
    Treatment,
    first_open_day,
)
from app.modules.audit.public import Change, record_audit
from app.shared.dates import india_date

READ = "expenses.invoice.read"
PREPARE = "expenses.invoice.prepare"
APPROVE = "expenses.invoice.approve"
SECOND = "expenses.invoice.second"
MANAGE_VENDORS = "expenses.vendor.manage"
APPROVE_BANK = "expenses.bank.approve"
READ_PAYMENTS = "expenses.payment.read"
PREPARE_PAYMENT = "expenses.payment.prepare"
APPROVE_PAYMENT = "expenses.payment.approve"
SECOND_PAYMENT = "expenses.payment.second"
PREPARE_BUDGET = "expenses.budget.prepare"
APPROVE_BUDGET = "expenses.budget.approve"
PROPOSE_POLICY = "expenses.policy.propose"
APPROVE_POLICY = "expenses.policy.approve"


class NotOpen(Conflict):
    code = "expenses.not_in_this_state"
    title = "This is no longer in a state that allows this"


def today(clock: Clock) -> date:
    return india_date(clock.now())


def refuse(field: str, code: str, message: str) -> Invalid:
    return Invalid(fields=[FieldError(field, code, message)])


def refuse_if(problems: Sequence[FieldError]) -> None:
    if problems:
        raise Invalid(fields=problems)


def entry_day(uow: SocietyUnitOfWork, clock: Clock, day: date, field: str) -> date:
    """The day itself. If its month is closed, the first day that is open, which has begun."""
    found = first_open_day(uow, day)
    if found > max(day, today(clock)):
        raise refuse(field, "month_closed", "This month is closed")
    return found


def account_for(books: Books, account_id: uuid.UUID | None, fund_id: uuid.UUID) -> uuid.UUID | None:
    """Spending from a direct fund goes straight to its balance, so nobody has to choose."""
    fund = books.funds.get(fund_id)
    if fund is None or fund.treatment != Treatment.DIRECT:
        return account_id
    account = books.accounts.get(account_id) if account_id else None
    if account is not None and account.type == AccountType.ASSET:
        return account_id
    return fund.balance_account_id


def audit(
    uow: SocietyUnitOfWork,
    clock: Clock,
    what: str,
    table: str,
    object_id: uuid.UUID,
    values: Mapping[str, str | Decimal | date | bool | None] | None = None,
    reason: str | None = None,
) -> None:
    record_audit(
        uow,
        clock,
        action=f"expenses.{what}",
        object_type=f"expenses.{table}",
        object_id=object_id,
        changes={
            name: Change(None, None if value is None else str(value))
            for name, value in (values or {}).items()
        },
        reason=reason,
    )
