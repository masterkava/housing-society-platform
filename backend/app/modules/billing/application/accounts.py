"""What each member owes, and what this module tells the ledger."""

import uuid
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import and_, func, select

from app.core.database import SocietyUnitOfWork
from app.core.records import get_row
from app.modules.accounting.public import (
    ZERO,
    Books,
    CheckResult,
    SubLedgerKind,
    SystemKey,
    balances_of_control,
)
from app.modules.billing.application.common import READ_ACCOUNTS
from app.modules.billing.infrastructure.tables import (
    Advance,
    OpenItem,
    OpenItemComponent,
    ReceivableAccount,
)
from app.modules.people.public import known_parties
from app.modules.society.public import known_units


@dataclass(frozen=True)
class AccountShown:
    account: ReceivableAccount
    flat: str | None
    party: str
    owed: Decimal
    advance: Decimal


@dataclass(frozen=True)
class AccountList:
    items: Sequence[AccountShown]
    owed: Decimal
    advance: Decimal


def list_accounts(uow: SocietyUnitOfWork) -> AccountList:
    """All of them, in the order of the flats. There is about one for each flat."""
    uow.authorise(READ_ACCOUNTS)
    rows = uow.session.scalars(
        select(ReceivableAccount).where(ReceivableAccount.society_id == uow.society_id)
    ).all()
    found = _show(uow, rows)
    return AccountList(
        found,
        sum((one.owed for one in found), ZERO),
        sum((one.advance for one in found), ZERO),
    )


def _show(uow: SocietyUnitOfWork, rows: Sequence[ReceivableAccount]) -> list[AccountShown]:
    ids = [row.id for row in rows]
    # Nothing is paid here yet, so all of every item is still owed.
    owed = {
        row.account_id: row.amount
        for row in uow.session.execute(
            select(OpenItem.account_id, func.sum(OpenItem.total).label("amount"))
            .where(OpenItem.society_id == uow.society_id, OpenItem.account_id.in_(ids))
            .group_by(OpenItem.account_id)
        )
    }
    advances = {
        row.account_id: row.amount
        for row in uow.session.execute(
            select(Advance.account_id, func.sum(Advance.amount).label("amount"))
            .where(Advance.society_id == uow.society_id, Advance.account_id.in_(ids))
            .group_by(Advance.account_id)
        )
    }
    units = known_units(uow, {row.unit_id for row in rows if row.unit_id})
    people = known_parties(uow, {row.party_id for row in rows})

    def order(row: ReceivableAccount) -> tuple[str, str]:
        unit = units.get(row.unit_id) if row.unit_id else None
        return unit.sort_key if unit else "", people[row.party_id].display_name

    return [
        AccountShown(
            row,
            units[row.unit_id].label if row.unit_id else None,
            people[row.party_id].display_name,
            owed.get(row.id, ZERO),
            advances.get(row.id, ZERO),
        )
        for row in sorted(rows, key=order)
    ]


@dataclass(frozen=True)
class AccountDetail:
    shown: AccountShown
    # Each with its components, the oldest first.
    items: Sequence[tuple[OpenItem, Sequence[OpenItemComponent]]]
    advances: Sequence[Advance]


def read_account(uow: SocietyUnitOfWork, account_id: uuid.UUID) -> AccountDetail:
    uow.authorise(READ_ACCOUNTS)
    account = get_row(uow, ReceivableAccount, account_id)
    items = uow.session.scalars(
        select(OpenItem)
        .where(OpenItem.society_id == uow.society_id, OpenItem.account_id == account_id)
        .order_by(OpenItem.original_due_on, OpenItem.id)
    ).all()
    components = defaultdict(list)
    for row in uow.session.scalars(
        select(OpenItemComponent)
        .where(
            OpenItemComponent.society_id == uow.society_id,
            OpenItemComponent.item_id.in_([item.id for item in items]),
        )
        .order_by(OpenItemComponent.id)
    ):
        components[row.item_id].append(row)
    advances = uow.session.scalars(
        select(Advance)
        .where(Advance.society_id == uow.society_id, Advance.account_id == account_id)
        .order_by(Advance.id)
    ).all()
    (shown,) = _show(uow, [account])
    return AccountDetail(shown, [(item, components[item.id]) for item in items], advances)


# For the ledger


class ReceivableNames:
    """Implements `accounting.SubLedgerNames`."""

    kind = SubLedgerKind.RECEIVABLE_ACCOUNT

    def __call__(
        self, uow: SocietyUnitOfWork, ids: Collection[uuid.UUID]
    ) -> Mapping[uuid.UUID, str]:
        rows = uow.session.scalars(
            select(ReceivableAccount).where(
                ReceivableAccount.society_id == uow.society_id, ReceivableAccount.id.in_(ids)
            )
        ).all()
        return {
            one.account.id: f"{one.flat}, {one.party}" if one.flat else one.party
            for one in _show(uow, rows)
        }


def open_items_agree(uow: SocietyUnitOfWork) -> CheckResult:
    """Implements `accounting.LedgerCheck`: what is unpaid equals the receivables (invariant 6)."""
    books = Books(uow)
    items = uow.session.execute(
        select(OpenItem.account_id, OpenItemComponent.fund_id, func.sum(OpenItemComponent.amount))
        .join(
            OpenItemComponent,
            and_(
                OpenItemComponent.society_id == OpenItem.society_id,
                OpenItemComponent.item_id == OpenItem.id,
            ),
        )
        .where(OpenItem.society_id == uow.society_id)
        .group_by(OpenItem.account_id, OpenItemComponent.fund_id)
    )
    advances = uow.session.execute(
        select(Advance.account_id, Advance.fund_id, func.sum(Advance.amount))
        .where(Advance.society_id == uow.society_id)
        .group_by(Advance.account_id, Advance.fund_id)
    )
    for key, sign, rows in (
        (SystemKey.MEMBER_RECEIVABLES, 1, items),
        (SystemKey.ADVANCES_RECEIVED, -1, advances),
    ):
        here = {(account, fund): sign * amount for account, fund, amount in rows}
        account = books.system[key]
        if here != balances_of_control(uow, account.id):
            return CheckResult("open_items", False, account.name)
    return CheckResult("open_items", True)
