"""What each member owes, and what this module tells the ledger."""

import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select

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
from app.modules.billing.application.owed import (
    AdvanceLeft,
    Due,
    advances_by_fund,
    advances_of,
    balances_of,
    dues_of,
    unpaid_by_fund,
)
from app.modules.billing.infrastructure.tables import (
    BillRun,
    Invoice,
    Note,
    OpenItem,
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
    balances = balances_of(uow, [row.id for row in rows])
    units = known_units(uow, {row.unit_id for row in rows if row.unit_id})
    people = known_parties(uow, {row.party_id for row in rows})

    def order(row: ReceivableAccount) -> tuple[str, bool, str]:
        unit = units.get(row.unit_id) if row.unit_id else None
        former = row.closed_to_bills_on is not None
        return unit.sort_key if unit else "", former, people[row.party_id].display_name

    return [
        AccountShown(
            row,
            units[row.unit_id].label if row.unit_id else None,
            people[row.party_id].display_name,
            balances[row.id].owed,
            balances[row.id].advance,
        )
        for row in sorted(rows, key=order)
    ]


def show_accounts(uow: SocietyUnitOfWork, ids: Collection[uuid.UUID]) -> list[AccountShown]:
    """For use cases that have checked their own permission. In the order of the flats."""
    return _show(
        uow,
        uow.session.scalars(
            select(ReceivableAccount).where(
                ReceivableAccount.society_id == uow.society_id, ReceivableAccount.id.in_(ids)
            )
        ).all(),
    )


@dataclass(frozen=True)
class AccountDetail:
    shown: AccountShown
    # Unpaid, each with its components, the oldest first.
    items: Sequence[tuple[OpenItem, Sequence[Due]]]
    advances: Sequence[AdvanceLeft]


def read_account(
    uow: SocietyUnitOfWork, account_id: uuid.UUID, *, also_paid: bool = False
) -> AccountDetail:
    uow.authorise(READ_ACCOUNTS)
    return account_detail(uow, account_id, also_paid=also_paid)


def account_detail(
    uow: SocietyUnitOfWork, account_id: uuid.UUID, *, also_paid: bool = False
) -> AccountDetail:
    account = get_row(uow, ReceivableAccount, account_id)
    (shown,) = _show(uow, [account])
    items: dict[uuid.UUID, tuple[OpenItem, list[Due]]] = {}
    for due in dues_of(uow, [account_id], only_unpaid=not also_paid):
        items.setdefault(due.item.id, (due.item, []))[1].append(due)
    advances = [one for one in advances_of(uow, [account_id]) if one.left]
    return AccountDetail(shown, list(items.values()), advances)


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
        units = known_units(uow, {row.unit_id for row in rows if row.unit_id})
        people = known_parties(uow, {row.party_id for row in rows})
        return {
            row.id: f"{units[row.unit_id].label}, {people[row.party_id].display_name}"
            if row.unit_id
            else people[row.party_id].display_name
            for row in rows
        }


def open_items_agree(uow: SocietyUnitOfWork) -> CheckResult:
    """Implements `accounting.LedgerCheck`: what is unpaid equals the receivables (invariant 6)."""
    books = Books(uow)
    for key, sign, here in (
        (SystemKey.MEMBER_RECEIVABLES, 1, unpaid_by_fund(uow, None)),
        (SystemKey.ADVANCES_RECEIVED, -1, advances_by_fund(uow, None)),
    ):
        account = books.system[key]
        signed = {pair: sign * amount for pair, amount in here.items()}
        if signed != balances_of_control(uow, account.id):
            return CheckResult("open_items", False, account.name)
    return CheckResult("open_items", True)


def bills_complete(uow: SocietyUnitOfWork) -> CheckResult:
    """Implements `accounting.LedgerCheck`: no bills are half issued, and no number is missing."""
    if uow.session.scalar(
        select(BillRun.id).where(BillRun.society_id == uow.society_id, BillRun.status == "issuing")
    ):
        return CheckResult("bills_complete", False)
    gaps = select(Invoice.year_id).where(Invoice.society_id == uow.society_id)
    notes = select(Note.year_id).where(Note.society_id == uow.society_id)
    for query in (
        gaps.group_by(Invoice.year_id).having(func.max(Invoice.serial) != func.count()),
        notes.group_by(Note.year_id, Note.kind).having(func.max(Note.serial) != func.count()),
    ):
        if uow.session.scalar(query.limit(1)):
            return CheckResult("bills_complete", False)
    return CheckResult("bills_complete", True)
