"""What the use cases of this module share."""

import uuid
from collections.abc import Mapping, Sequence
from datetime import date

from sqlalchemy import func, select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import FieldError, Invalid
from app.modules.audit.public import Change, record_audit
from app.modules.billing.infrastructure.tables import Invoice
from app.shared.dates import india_date

READ_ACCOUNTS = "billing.account.read"
# The opening balances are a trial balance, so whoever may read the books may read them.
READ_BOOKS = "accounting.journal.read"
PREPARE_OPENING = "billing.opening.prepare"
APPROVE_OPENING = "billing.opening.approve"
MANAGE_CHARGES = "billing.charge.manage"
PREPARE_RUN = "billing.run.prepare"
APPROVE_RUN = "billing.run.approve"
PREPARE_ADJUSTMENT = "billing.adjustment.prepare"
APPROVE_ADJUSTMENT = "billing.adjustment.approve"
# A write-off and a transfer of arrears need another office after the treasurer.
SECOND_ADJUSTMENT = "billing.adjustment.second"
READ_OWN = "billing.own.read"
# What a message about a bill names, so that the app can open it.
INVOICE = "billing.invoice"


def today(clock: Clock) -> date:
    return india_date(clock.now())


def refuse(field: str, code: str, message: str) -> Invalid:
    return Invalid(fields=[FieldError(field, code, message)])


def refuse_if(problems: Sequence[FieldError]) -> None:
    if problems:
        raise Invalid(fields=problems)


def last_bill_date(uow: SocietyUnitOfWork) -> date | None:
    return uow.session.scalar(
        select(func.max(Invoice.bill_date)).where(Invoice.society_id == uow.society_id)
    )


def audit(
    uow: SocietyUnitOfWork,
    clock: Clock,
    what: str,
    table: str,
    object_id: uuid.UUID,
    values: Mapping[str, object] | None = None,
    reason: str | None = None,
) -> None:
    record_audit(
        uow,
        clock,
        action=f"billing.{what}",
        object_type=f"billing.{table}",
        object_id=object_id,
        changes={
            name: Change(None, None if value is None else str(value))
            for name, value in (values or {}).items()
        },
        reason=reason,
    )
