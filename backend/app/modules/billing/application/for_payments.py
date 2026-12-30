"""What `payments` may do to the accounts of members. It keeps the money and the receipts, and this
module keeps what is owed (FINANCIAL_ARCHITECTURE.md section 1).

The callers have checked their own permission.
"""

import uuid
from collections.abc import Collection, Mapping
from datetime import date
from decimal import Decimal

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import NotFound
from app.modules.accounting.public import Books, SystemKey, first_open_day
from app.modules.billing.application.common import last_bill_date
from app.modules.billing.application.credits import (
    CreditPlan,
    apply_advances,
    plan_credit,
)
from app.modules.billing.application.documents import (
    NewNote,
    Part,
    add_debit_note,
    correct_interest,
)
from app.modules.billing.application.members import accounts_on
from app.modules.billing.application.owed import lock_accounts
from app.modules.billing.application.settings import Policies


def account_of_flat(
    uow: SocietyUnitOfWork, clock: Clock, unit_id: uuid.UUID, day: date
) -> uuid.UUID | None:
    """Of whoever owned the flat on that day. Opened if there was none."""
    found = accounts_on(uow, clock, day, [unit_id]).get(unit_id)
    return found.id if found else None


def plan_receipts(
    uow: SocietyUnitOfWork, amounts: Mapping[uuid.UUID, Decimal], day: date
) -> list[CreditPlan]:
    """What each account's part settles. Holds the accounts until the end."""
    if lock_accounts(uow, amounts.keys()).keys() != amounts.keys():
        raise NotFound
    return [plan_credit(uow, account_id, amount, day) for account_id, amount in amounts.items()]


def settle_up(
    uow: SocietyUnitOfWork, clock: Clock, account_ids: Collection[uuid.UUID], day: date
) -> None:
    """After a receipt was recorded or taken back: interest that was charged for days after the
    payment is credited, and other advances settle what is open again."""
    last_bill = last_bill_date(uow)
    day = first_open_day(uow, max(day, last_bill or day))
    for _, account in sorted(lock_accounts(uow, account_ids).items()):
        correct_interest(uow, clock, account, day)
        apply_advances(uow, clock, account.id, day)


def charge_for_bounce(
    uow: SocietyUnitOfWork, clock: Clock, account_id: uuid.UUID, cheque: str, day: date
) -> uuid.UUID | None:
    """A debit note over the society's charge for a returned cheque, if it has one."""
    policy = Policies(uow).on(day)
    if not policy.bounce_charge:
        return None
    books = Books(uow)
    part = Part(
        "charge",
        "Charge for a returned cheque",
        books.general.id,
        books.system[SystemKey.OTHER_INCOME].id,
        policy.bounce_charge,
    )
    new = NewNote(
        account_id=account_id,
        cause="bounce",
        reason=f"The bank returned cheque {cheque}",
        day=day,
        parts=[part],
        prepared_by=None,
    )
    return add_debit_note(uow, clock, books, new, day).id
