"""Which account a flat is billed on. An account follows the owners, not the flat (ADR-025)."""

import uuid
from collections import defaultdict
from collections.abc import Collection
from datetime import date

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.modules.billing.infrastructure.tables import AccountTenure, ReceivableAccount
from app.modules.property.public import Tenure, ownership_on, tenures_by_id
from app.shared.identifiers import new_id


def accounts_on(
    uow: SocietyUnitOfWork, clock: Clock, day: date, unit_ids: Collection[uuid.UUID] | None = None
) -> dict[uuid.UUID, ReceivableAccount]:
    """The account of whoever owned each flat on that day, by flat. It is opened when it is needed.
    Flats without an owner are left out. The caller has checked its permission."""
    uow.lock("billing-accounts")
    tenures = ownership_on(uow, day, unit_ids)
    rows = uow.session.scalars(
        select(ReceivableAccount).where(
            ReceivableAccount.society_id == uow.society_id,
            ReceivableAccount.kind == "member",
            ReceivableAccount.unit_id.in_(tenures.keys()),
        )
    ).all()
    accounts = {row.id: row for row in rows}
    links = uow.session.execute(
        select(AccountTenure.account_id, AccountTenure.tenure_id).where(
            AccountTenure.society_id == uow.society_id,
            AccountTenure.account_id.in_(accounts.keys()),
        )
    ).all()
    linked = tenures_by_id(uow, {link.tenure_id for link in links})
    covered: dict[uuid.UUID, list[Tenure]] = defaultdict(list)
    for link in links:
        covered[link.account_id].append(linked[link.tenure_id])
    by_tenure = {link.tenure_id: link.account_id for link in links}
    current = {row.unit_id: row for row in rows if row.closed_to_bills_on is None}

    found = {}
    for unit_id, tenure in tenures.items():
        if tenure.id in by_tenure:
            found[unit_id] = accounts[by_tenure[tenure.id]]
        else:
            account = current.get(unit_id)
            found[unit_id] = _account_for(
                uow, clock, day, tenure, account, covered[account.id] if account else []
            )
    uow.session.flush()
    return found


def _account_for(
    uow: SocietyUnitOfWork,
    clock: Clock,
    day: date,
    tenure: Tenure,
    account: ReceivableAccount | None,
    covered: Collection[Tenure],
) -> ReceivableAccount:
    """For an ownership that no account covers yet."""
    if account is not None:
        latest = max(covered, key=_since, default=None)
        owners = latest.owners if latest else {account.party_id}
        newer = latest is None or _since(tenure) >= _since(latest)
        if newer and not owners.isdisjoint(tenure.owners):
            if account.party_id not in tenure.owners:
                account.party_id = tenure.primary_party_id
            return _link(uow, clock, account, tenure)
        if not newer:
            # A bill for the time before the present owners.
            return _open(uow, clock, tenure, day, closed_on=tenure.until or day)
        account.closed_to_bills_on = tenure.since or day
        uow.session.flush()
    return _open(uow, clock, tenure, day, closed_on=None)


def _since(tenure: Tenure) -> date:
    return tenure.since or date.min


def _open(
    uow: SocietyUnitOfWork, clock: Clock, tenure: Tenure, day: date, closed_on: date | None
) -> ReceivableAccount:
    row = ReceivableAccount(
        id=new_id(),
        society_id=uow.society_id,
        kind="member",
        party_id=tenure.primary_party_id,
        unit_id=tenure.unit_id,
        opened_on=day,
        closed_to_bills_on=closed_on,
        created_at=clock.now(),
        created_by=uow.context.actor.user_id,
    )
    uow.session.add(row)
    uow.session.flush()
    return _link(uow, clock, row, tenure)


def _link(
    uow: SocietyUnitOfWork, clock: Clock, account: ReceivableAccount, tenure: Tenure
) -> ReceivableAccount:
    uow.session.add(
        AccountTenure(
            id=new_id(),
            society_id=uow.society_id,
            account_id=account.id,
            tenure_id=tenure.id,
            created_at=clock.now(),
        )
    )
    return account
