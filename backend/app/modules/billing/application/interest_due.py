"""Interest on what an account owes, and what was charged of it already.

It is always worked out from the first day again. What differs from the charges that exist, for
example because a payment was reported late, is then corrected, and no day is charged twice.
"""

import uuid
from collections import defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import and_, func, select, update
from sqlalchemy.dialects.postgresql import Range

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.modules.accounting.public import ZERO
from app.modules.billing.application.owed import Due, dues_of
from app.modules.billing.application.settings import Policies
from app.modules.billing.domain.interest import (
    Charged,
    Part,
    Rate,
    Terms,
    first_day,
    interest_on,
)
from app.modules.billing.infrastructure.tables import (
    Allocation,
    Credit,
    InterestCharge,
    Note,
    NoteLine,
    OpenItem,
    OpenItemComponent,
    ReceivableAccount,
)
from app.shared.identifiers import new_id

# These say that the amount was never owed, and not only from the day of the note.
FROM_THE_START = ("correction", "cancellation")


@dataclass(frozen=True)
class Recount:
    """How the charges that exist differ from what they should be."""

    wrong: list[InterestCharge]
    missing: list[Charged]

    @property
    def net(self) -> Decimal:
        return sum((one.amount for one in self.missing), ZERO) - sum(
            (one.amount for one in self.wrong), ZERO
        )


def recount(
    uow: SocietyUnitOfWork, account: ReceivableAccount, until: date | None = None
) -> Recount:
    """Up to that day, which is not covered itself. Without one, only the days that were charged."""
    return recount_all(uow, [account], until)[account.id]


def recount_all(
    uow: SocietyUnitOfWork, accounts: Collection[ReceivableAccount], until: date | None = None
) -> dict[uuid.UUID, Recount]:
    by_id = {account.id: account for account in accounts}
    found = {account_id: Recount([], []) for account_id in by_id}
    items: dict[uuid.UUID, list[Due]] = defaultdict(list)
    for due in dues_of(uow, by_id.keys()):
        if (
            due.item.interest_known
            and due.component.kind == "principal"
            and due.component.bears_interest
        ):
            items[due.item.id].append(due)
    ids = [due.component.id for dues in items.values() for due in dues]
    if not ids:
        return found
    policies = Policies(uow)
    rates = [Rate(one.starts_on, one.interest_percent) for one in reversed(policies.all)]
    settled, moved = _settled(uow, ids), _moved_away(uow, by_id.keys())
    charged = _charged(uow, ids)
    for dues in items.values():
        item = dues[0].item
        rows = [row for due in dues for row in charged[due.component.id]]
        ends = [_end(row) for row in rows]
        if until is not None and item.id not in moved:
            ends.append(until)
        if not ends:
            continue
        grace = policies.on(item.due_on).grace_days
        start = first_day(item.due_on, grace, _not_before(by_id[item.account_id], item))
        cuts = {day for row in rows for day in (_start(row), _end(row))}
        wanted = interest_on(
            [
                Part(due.component.id, due.component.amount, settled[due.component.id])
                for due in dues
            ],
            start,
            max(ends),
            Terms(rates, cuts),
        )
        exists = {_facts(row): row for row in rows}
        right = {_facts_of(one) for one in wanted}
        one_account = found[item.account_id]
        one_account.wrong.extend(row for facts, row in exists.items() if facts not in right)
        one_account.missing.extend(one for one in wanted if _facts_of(one) not in exists)
    return found


def _not_before(account: ReceivableAccount, item: OpenItem) -> date:
    """The old books have charged the time before."""
    if item.interest_from is not None:
        return item.interest_from
    return account.opened_on if item.source_type == "opening" else item.due_on


def _start(row: InterestCharge) -> date:
    return row.days.lower or date.min


def _end(row: InterestCharge) -> date:
    return row.days.upper or date.max


type _Facts = tuple[uuid.UUID, date, date, Decimal, Decimal, Decimal]


def _facts(row: InterestCharge) -> _Facts:
    return row.component_id, _start(row), _end(row), row.principal, row.percent, row.amount


def _facts_of(one: Charged) -> _Facts:
    return one.component_id, one.start, one.end, one.principal, one.percent, one.amount


def _charged(
    uow: SocietyUnitOfWork, component_ids: Collection[uuid.UUID]
) -> Mapping[uuid.UUID, list[InterestCharge]]:
    found: dict[uuid.UUID, list[InterestCharge]] = defaultdict(list)
    for row in uow.session.scalars(
        select(InterestCharge)
        .where(
            InterestCharge.society_id == uow.society_id,
            InterestCharge.component_id.in_(component_ids),
            InterestCharge.released_at.is_(None),
        )
        .execution_options(populate_existing=True)
    ):
        found[row.component_id].append(row)
    return found


def _settled(
    uow: SocietyUnitOfWork, component_ids: Collection[uuid.UUID]
) -> Mapping[uuid.UUID, list[tuple[date, Decimal]]]:
    """What was settled of each component on which day. A correction counts in full from the due
    date, even if the member had paid already and it became an advance."""
    found: dict[uuid.UUID, list[tuple[date, Decimal]]] = defaultdict(list)
    never_owed = select(Note.id).where(
        Note.society_id == uow.society_id,
        Note.kind == "credit_note",
        Note.cause.in_(FROM_THE_START),
    )
    for component_id, day, amount in uow.session.execute(
        select(Allocation.component_id, Credit.effective_on, func.sum(Allocation.amount))
        .join(
            Credit,
            and_(Credit.society_id == Allocation.society_id, Credit.id == Allocation.credit_id),
        )
        .where(
            Allocation.society_id == uow.society_id,
            Allocation.component_id.in_(component_ids),
            Credit.source_id.not_in(never_owed),
        )
        .group_by(Allocation.component_id, Credit.effective_on)
    ):
        found[component_id].append((day, amount))
    for component_id, day, amount in uow.session.execute(
        select(NoteLine.component_id, OpenItem.due_on, func.sum(NoteLine.amount))
        .join(Note, and_(Note.society_id == NoteLine.society_id, Note.id == NoteLine.note_id))
        .join(OpenItem, and_(OpenItem.society_id == Note.society_id, OpenItem.id == Note.item_id))
        .where(
            NoteLine.society_id == uow.society_id,
            NoteLine.component_id.in_(component_ids),
            NoteLine.note_id.in_(never_owed),
        )
        .group_by(NoteLine.component_id, OpenItem.due_on)
    ):
        found[component_id].append((day, amount))
    return found


def _moved_away(uow: SocietyUnitOfWork, account_ids: Collection[uuid.UUID]) -> set[uuid.UUID]:
    """Items that a buyer has taken over. Their new account goes on with the interest."""
    return set(
        uow.session.scalars(
            select(OpenItemComponent.item_id)
            .join(
                Allocation,
                and_(
                    Allocation.society_id == OpenItemComponent.society_id,
                    Allocation.component_id == OpenItemComponent.id,
                ),
            )
            .join(
                Credit,
                and_(Credit.society_id == Allocation.society_id, Credit.id == Allocation.credit_id),
            )
            .where(
                Credit.society_id == uow.society_id,
                Credit.account_id.in_(account_ids),
                Credit.source_type == "transfer",
            )
        )
    )


def store(
    uow: SocietyUnitOfWork, clock: Clock, found: Recount, charged_as: uuid.UUID | None
) -> None:
    """Replaces what was wrong. Without `charged_as`, the days stay part of the same bill."""
    before: dict[uuid.UUID, list[InterestCharge]] = defaultdict(list)
    for row in found.wrong:
        before[row.component_id].append(row)
    if found.wrong:
        release(uow, clock, [row.id for row in found.wrong])
    rows = []
    for one in found.missing:
        bill = charged_as
        if bill is None:
            around = before.get(one.component_id) or found.wrong
            bill = next(
                (row for row in around if _start(row) <= one.start < _end(row)), around[0]
            ).charged_as
        rows.append(
            InterestCharge(
                id=new_id(),
                society_id=uow.society_id,
                component_id=one.component_id,
                days=Range(one.start, one.end),
                principal=one.principal,
                percent=one.percent,
                amount=one.amount,
                charged_as=bill,
                created_at=clock.now(),
            )
        )
    uow.session.add_all(rows)
    uow.session.flush()


def release(uow: SocietyUnitOfWork, clock: Clock, ids: Collection[uuid.UUID]) -> None:
    uow.session.execute(
        update(InterestCharge)
        .where(InterestCharge.society_id == uow.society_id, InterestCharge.id.in_(ids))
        .values(released_at=clock.now())
    )


def too_much(found: Recount) -> dict[uuid.UUID, Decimal]:
    """By the interest of which bill, the last one first. Together they are at least the net."""
    change: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    days: dict[uuid.UUID, date] = {}
    for row in found.wrong:
        change[row.charged_as] += row.amount
        days[row.charged_as] = max(days.get(row.charged_as, date.min), _end(row))
    for one in found.missing:
        for row in found.wrong:
            if row.component_id == one.component_id and _start(row) <= one.start < _end(row):
                change[row.charged_as] -= one.amount
                break
    return {
        bill: change[bill]
        for bill in sorted(change, key=lambda bill: (days[bill], bill), reverse=True)
        if change[bill] > 0
    }


def next_day(uow: SocietyUnitOfWork, account: ReceivableAccount, item: OpenItem) -> date:
    """The first day for which nobody has charged interest on this item."""
    covered = uow.session.scalar(
        select(func.max(func.upper(InterestCharge.days)))
        .join(
            OpenItemComponent,
            and_(
                OpenItemComponent.society_id == InterestCharge.society_id,
                OpenItemComponent.id == InterestCharge.component_id,
            ),
        )
        .where(
            InterestCharge.society_id == uow.society_id,
            InterestCharge.released_at.is_(None),
            OpenItemComponent.item_id == item.id,
        )
    )
    return max(covered or date.min, _not_before(account, item))


def release_of_bill(uow: SocietyUnitOfWork, clock: Clock, item_id: uuid.UUID) -> None:
    """The bill is cancelled, so the days that it charged can be charged again."""
    ids = uow.session.scalars(
        select(InterestCharge.id)
        .join(
            OpenItemComponent,
            and_(
                OpenItemComponent.society_id == InterestCharge.society_id,
                OpenItemComponent.id == InterestCharge.charged_as,
            ),
        )
        .where(
            InterestCharge.society_id == uow.society_id,
            InterestCharge.released_at.is_(None),
            OpenItemComponent.item_id == item_id,
        )
    ).all()
    release(uow, clock, ids)
