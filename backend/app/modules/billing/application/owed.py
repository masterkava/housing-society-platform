"""What is unpaid. Dues never change, so this is always their amount less what was allocated."""

import uuid
from collections import defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import Select, and_, func, select

from app.core.database import SocietyUnitOfWork
from app.modules.accounting.public import ZERO
from app.modules.billing.domain.settling import Unpaid
from app.modules.billing.infrastructure.tables import (
    Advance,
    AdvanceUse,
    Allocation,
    Credit,
    OpenItem,
    OpenItemComponent,
    ReceivableAccount,
)


def lock_accounts(
    uow: SocietyUnitOfWork, ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, ReceivableAccount]:
    """Whoever changes what an account owes holds it until the end, always in this order, and
    before anything else is locked."""
    rows = uow.session.scalars(
        select(ReceivableAccount)
        .where(ReceivableAccount.society_id == uow.society_id, ReceivableAccount.id.in_(ids))
        .order_by(ReceivableAccount.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return {row.id: row for row in rows}


@dataclass(frozen=True)
class Due:
    """One component of an item, and what is unpaid of it."""

    item: OpenItem
    component: OpenItemComponent
    settled: Decimal

    @property
    def unpaid(self) -> Decimal:
        return self.component.amount - self.settled

    def as_unpaid(self) -> Unpaid:
        return Unpaid(
            self.component.id,
            self.item.id,
            self.item.due_on,
            self.component.kind,
            self.component.fund_id,
            self.unpaid,
        )


def dues_of(
    uow: SocietyUnitOfWork,
    account_ids: Collection[uuid.UUID],
    *,
    as_of: date | None = None,
    only_unpaid: bool = False,
) -> list[Due]:
    """`as_of` counts what the ledger held at the end of that day."""
    settled = _settled(uow).where(Credit.account_id.in_(account_ids))
    if as_of is not None:
        settled = settled.where(Credit.entered_on <= as_of)
    amounts = settled.subquery()
    amount = func.coalesce(amounts.c.amount, ZERO)
    query = (
        select(OpenItem, OpenItemComponent, amount)
        .join(
            OpenItemComponent,
            and_(
                OpenItemComponent.society_id == OpenItem.society_id,
                OpenItemComponent.item_id == OpenItem.id,
            ),
        )
        .outerjoin(amounts, amounts.c.component_id == OpenItemComponent.id)
        .where(OpenItem.society_id == uow.society_id, OpenItem.account_id.in_(account_ids))
        .order_by(OpenItem.due_on, OpenItem.id, OpenItemComponent.id)
    )
    if only_unpaid:
        query = query.where(OpenItemComponent.amount > amount)
    if as_of is not None:
        query = query.join(
            ReceivableAccount,
            and_(
                ReceivableAccount.society_id == OpenItem.society_id,
                ReceivableAccount.id == OpenItem.account_id,
            ),
        ).where(func.coalesce(OpenItem.entered_on, ReceivableAccount.opened_on) <= as_of)
    return [Due(item, component, paid) for item, component, paid in uow.session.execute(query)]


def _settled(uow: SocietyUnitOfWork) -> Select[uuid.UUID, Decimal]:
    """By component."""
    return (
        select(Allocation.component_id, func.sum(Allocation.amount).label("amount"))
        .join(
            Credit,
            and_(Credit.society_id == Allocation.society_id, Credit.id == Allocation.credit_id),
        )
        .where(Allocation.society_id == uow.society_id)
        .group_by(Allocation.component_id)
    )


@dataclass(frozen=True)
class AdvanceLeft:
    advance: Advance
    used: Decimal

    @property
    def left(self) -> Decimal:
        return self.advance.amount - self.used


def advances_of(uow: SocietyUnitOfWork, account_ids: Collection[uuid.UUID]) -> list[AdvanceLeft]:
    """The oldest first, also those that are used up."""
    used = {
        row.advance_id: row.amount
        for row in uow.session.execute(
            select(AdvanceUse.advance_id, func.sum(AdvanceUse.amount).label("amount"))
            .join(
                Advance,
                and_(
                    Advance.society_id == AdvanceUse.society_id,
                    Advance.id == AdvanceUse.advance_id,
                ),
            )
            .where(AdvanceUse.society_id == uow.society_id, Advance.account_id.in_(account_ids))
            .group_by(AdvanceUse.advance_id)
        )
    }
    rows = uow.session.scalars(
        select(Advance)
        .where(Advance.society_id == uow.society_id, Advance.account_id.in_(account_ids))
        .order_by(Advance.id)
    )
    return [AdvanceLeft(row, used.get(row.id, ZERO)) for row in rows]


@dataclass(frozen=True)
class Balance:
    owed: Decimal = ZERO
    advance: Decimal = ZERO

    @property
    def net(self) -> Decimal:
        """Below zero, the society owes the member."""
        return self.owed - self.advance


type ByFund = dict[tuple[uuid.UUID, uuid.UUID], Decimal]


def unpaid_by_fund(uow: SocietyUnitOfWork, account_ids: Collection[uuid.UUID] | None) -> ByFund:
    """By account and fund, without those that owe nothing. None: every account."""
    settled = _settled(uow)
    if account_ids is not None:
        settled = settled.where(Credit.account_id.in_(account_ids))
    amounts = settled.subquery()
    query = (
        select(
            OpenItem.account_id,
            OpenItemComponent.fund_id,
            func.sum(OpenItemComponent.amount - func.coalesce(amounts.c.amount, ZERO)),
        )
        .join(
            OpenItemComponent,
            and_(
                OpenItemComponent.society_id == OpenItem.society_id,
                OpenItemComponent.item_id == OpenItem.id,
            ),
        )
        .outerjoin(amounts, amounts.c.component_id == OpenItemComponent.id)
        .where(OpenItem.society_id == uow.society_id)
        .group_by(OpenItem.account_id, OpenItemComponent.fund_id)
    )
    if account_ids is not None:
        query = query.where(OpenItem.account_id.in_(account_ids))
    return {
        (account, fund): amount for account, fund, amount in uow.session.execute(query) if amount
    }


def advances_by_fund(uow: SocietyUnitOfWork, account_ids: Collection[uuid.UUID] | None) -> ByFund:
    used = (
        select(AdvanceUse.advance_id, func.sum(AdvanceUse.amount).label("amount"))
        .where(AdvanceUse.society_id == uow.society_id)
        .group_by(AdvanceUse.advance_id)
        .subquery()
    )
    query = (
        select(
            Advance.account_id,
            Advance.fund_id,
            func.sum(Advance.amount - func.coalesce(used.c.amount, ZERO)),
        )
        .outerjoin(used, used.c.advance_id == Advance.id)
        .where(Advance.society_id == uow.society_id)
        .group_by(Advance.account_id, Advance.fund_id)
    )
    if account_ids is not None:
        query = query.where(Advance.account_id.in_(account_ids))
    return {
        (account, fund): amount for account, fund, amount in uow.session.execute(query) if amount
    }


def balances_of(
    uow: SocietyUnitOfWork, account_ids: Collection[uuid.UUID]
) -> Mapping[uuid.UUID, Balance]:
    owed: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    paid: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for (account_id, _), amount in unpaid_by_fund(uow, account_ids).items():
        owed[account_id] += amount
    for (account_id, _), amount in advances_by_fund(uow, account_ids).items():
        paid[account_id] += amount
    return {account_id: Balance(owed[account_id], paid[account_id]) for account_id in account_ids}
