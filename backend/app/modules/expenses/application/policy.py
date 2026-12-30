"""How the society approves spending, and the steps that every document goes through."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict
from app.core.records import created, get_row
from app.modules.accounting.public import SecondPersonNeeded
from app.modules.expenses.application.common import (
    APPROVE_POLICY,
    PROPOSE_POLICY,
    READ,
    NotOpen,
    audit,
    refuse,
)
from app.modules.expenses.infrastructure.tables import (
    ExpensePolicy,
    PaymentVoucher,
    VendorInvoice,
)
from app.modules.identity.public import require_recent_second_factor


class AlreadyProposed(Conflict):
    code = "expenses.already_proposed"
    title = "Another change is waiting for a decision"


@dataclass(frozen=True)
class Rules:
    """Without a decision of the society, two people for everything, and a second office for money
    that is kept for a purpose."""

    second_above: Decimal | None = None
    alone_up_to: Decimal | None = None
    restricted_second: bool = True
    over_budget: str = "warn"


def current_rules(uow: SocietyUnitOfWork) -> Rules:
    row = _latest(uow, "approved")
    if row is None:
        return Rules()
    return Rules(row.second_above, row.alone_up_to, row.restricted_second, row.over_budget)


def _latest(uow: SocietyUnitOfWork, status: str) -> ExpensePolicy | None:
    return uow.session.scalar(
        select(ExpensePolicy)
        .where(ExpensePolicy.society_id == uow.society_id, ExpensePolicy.status == status)
        .order_by(ExpensePolicy.decided_at.desc(), ExpensePolicy.id.desc())
        .limit(1)
    )


@dataclass(frozen=True)
class PolicyShown:
    rules: Rules
    current: ExpensePolicy | None
    proposed: ExpensePolicy | None


def read_policy(uow: SocietyUnitOfWork) -> PolicyShown:
    uow.authorise(READ)
    return PolicyShown(current_rules(uow), _latest(uow, "approved"), _latest(uow, "proposed"))


def propose_policy(uow: SocietyUnitOfWork, clock: Clock, new: Rules, decision: str) -> None:
    uow.authorise(PROPOSE_POLICY)
    if new.second_above is not None and (new.alone_up_to or 0) > new.second_above:
        raise refuse("body.alone_up_to", "above_second", "Choose a smaller amount")
    uow.lock("expenses-policy")
    if _latest(uow, "proposed"):
        raise AlreadyProposed
    row = ExpensePolicy(
        **created(uow, clock),
        second_above=new.second_above,
        alone_up_to=new.alone_up_to,
        restricted_second=new.restricted_second,
        over_budget=new.over_budget,
        decision=decision,
        status="proposed",
    )
    uow.session.add(row)
    uow.session.flush()
    _audit(uow, clock, "proposed", row)


def decide_policy(
    uow: SocietyUnitOfWork, clock: Clock, policy_id: uuid.UUID, *, approve: bool, reason: str | None
) -> None:
    uow.authorise(APPROVE_POLICY)
    if approve:
        require_recent_second_factor(uow, clock)
    row = get_row(uow, ExpensePolicy, policy_id, lock=True)
    if row.status != "proposed":
        raise NotOpen
    if row.created_by == uow.context.actor.user_id:
        raise SecondPersonNeeded
    row.status = "approved" if approve else "refused"
    row.decided_at, row.decided_by = clock.now(), uow.context.actor.user_id
    row.decision_reason = reason
    uow.session.flush()
    _audit(uow, clock, row.status, row)


def _audit(uow: SocietyUnitOfWork, clock: Clock, what: str, row: ExpensePolicy) -> None:
    values = {
        "second_above": row.second_above,
        "alone_up_to": row.alone_up_to,
        "restricted_second": row.restricted_second,
        "over_budget": row.over_budget,
    }
    audit(uow, clock, f"policy.{what}", "expense_policy", row.id, values, row.decision)


# The steps of a bill and of a payment

type Document = VendorInvoice | PaymentVoucher


def hand_in(
    uow: SocietyUnitOfWork, clock: Clock, row: Document, second_reasons: Sequence[str]
) -> None:
    row.status = "submitted"
    row.submitted_at, row.submitted_by = clock.now(), uow.context.actor.user_id
    row.second_reasons = list(second_reasons)
    forget_decisions(row)
    row.decision_reason = None


def forget_decisions(row: Document) -> None:
    row.approved_at = row.approved_by = row.seconded_at = row.seconded_by = None
    row.alone = False


def _prepared_by_me(uow: SocietyUnitOfWork, row: Document) -> bool:
    return uow.context.actor.user_id in (row.submitted_by, row.created_by)


def agree(uow: SocietyUnitOfWork, clock: Clock, row: Document, amount: Decimal) -> bool:
    """The first approval. Whether nobody else is needed."""
    if row.status != "submitted":
        raise NotOpen
    if _prepared_by_me(uow, row):
        limit = current_rules(uow).alone_up_to
        if limit is None or amount > limit or row.second_reasons:
            raise SecondPersonNeeded
        row.alone = True
    row.approved_at, row.approved_by = clock.now(), uow.context.actor.user_id
    row.decision_reason = None
    if row.second_reasons:
        row.status = "seconding"
        return False
    return True


def agree_second(uow: SocietyUnitOfWork, clock: Clock, row: Document) -> None:
    if row.status != "seconding":
        raise NotOpen
    if _prepared_by_me(uow, row) or row.approved_by == uow.context.actor.user_id:
        raise SecondPersonNeeded
    row.seconded_at, row.seconded_by = clock.now(), uow.context.actor.user_id


def may_refuse(uow: SocietyUnitOfWork, row: Document, second: str) -> None:
    """The treasurer refuses what was handed in. The second office refuses after that."""
    if row.status not in ("submitted", "seconding"):
        raise NotOpen
    if row.status == "seconding":
        uow.authorise(second)
    if _prepared_by_me(uow, row):
        raise SecondPersonNeeded


def ask_to_cancel(uow: SocietyUnitOfWork, clock: Clock, row: Document, reason: str) -> None:
    row.cancel_asked_at, row.cancel_reason = clock.now(), reason
    row.cancel_asked_by = uow.context.actor.user_id


def require_asked(uow: SocietyUnitOfWork, row: Document) -> None:
    if row.cancel_asked_at is None:
        raise NotOpen
    if row.cancel_asked_by == uow.context.actor.user_id:
        raise SecondPersonNeeded


def keep(row: Document) -> None:
    """Nobody wants it cancelled any more."""
    row.cancel_asked_at = row.cancel_asked_by = row.cancel_reason = row.cancel_on = None
