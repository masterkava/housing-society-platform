"""Whatever reduces what a member owes: receipts, advances, credit notes, write-offs and transfers.

The caller posts the entry. It first plans what the credit settles, posts exactly those lines, and
then records the credit with the entry.
"""

import uuid
from collections import defaultdict
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.modules.accounting.public import (
    ZERO,
    Books,
    EntryType,
    Line,
    Posting,
    SubLedger,
    SubLedgerKind,
    SystemKey,
    post,
)
from app.modules.billing.application.owed import advances_of, dues_of
from app.modules.billing.application.settings import Policies
from app.modules.billing.domain.settling import Order, Settled, settle
from app.modules.billing.infrastructure.tables import (
    Advance,
    AdvanceUse,
    Allocation,
    Credit,
    OpenItemComponent,
)
from app.shared.identifiers import new_id


def on_account(account_id: uuid.UUID) -> SubLedger:
    return SubLedger(SubLedgerKind.RECEIVABLE_ACCOUNT, account_id)


@dataclass(frozen=True)
class CreditPlan:
    account_id: uuid.UUID
    amount: Decimal
    settled: Sequence[Settled]
    policy_id: uuid.UUID | None = None

    @property
    def left(self) -> Decimal:
        """Becomes an advance."""
        return self.amount - sum((one.amount for one in self.settled), ZERO)

    def lines(self, books: Books) -> list[Line]:
        """The credit side of the entry."""
        of = on_account(self.account_id)
        receivables = books.system[SystemKey.MEMBER_RECEIVABLES].id
        advances = books.system[SystemKey.ADVANCES_RECEIVED].id
        found = [
            Line(receivables, fund_id, credit=amount, sub_ledger=of)
            for fund_id, amount in _by_fund(self.settled).items()
        ]
        if self.left:
            found.append(Line(advances, books.general.id, credit=self.left, sub_ledger=of))
        return found


def _by_fund(settled: Iterable[Settled]) -> dict[uuid.UUID, Decimal]:
    found: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for one in settled:
        found[one.fund_id] += one.amount
    return dict(found)


def plan_credit(
    uow: SocietyUnitOfWork, account_id: uuid.UUID, amount: Decimal, day: date
) -> CreditPlan:
    """The oldest dues first, in the order that the society has chosen. The caller holds the
    account."""
    policy = Policies(uow).on(day)
    dues = [due.as_unpaid() for due in dues_of(uow, [account_id], only_unpaid=True)]
    settled, _ = settle(amount, dues, Order(policy.settling_order))
    return CreditPlan(account_id, amount, settled, policy.id)


@dataclass(frozen=True)
class CreditSource:
    type: str
    id: uuid.UUID
    reference: str | None
    effective_on: date
    entered_on: date


def record_credit(
    uow: SocietyUnitOfWork,
    clock: Clock,
    books: Books,
    plan: CreditPlan,
    source: CreditSource,
    entry_id: uuid.UUID,
) -> Credit:
    credit = Credit(
        id=new_id(),
        society_id=uow.society_id,
        account_id=plan.account_id,
        source_type=source.type,
        source_id=source.id,
        reference=source.reference,
        amount=plan.amount,
        effective_on=source.effective_on,
        entered_on=source.entered_on,
        policy_id=plan.policy_id,
        entry_id=entry_id,
        created_at=clock.now(),
    )
    uow.session.add(credit)
    uow.session.flush()
    uow.session.add_all(
        Allocation(
            id=new_id(),
            society_id=uow.society_id,
            credit_id=credit.id,
            component_id=one.component_id,
            amount=one.amount,
        )
        for one in plan.settled
    )
    if source.type == "advance":
        _use(uow, source.id, "applied", plan.amount, credit.id)
    elif plan.left:
        uow.session.add(
            Advance(
                id=new_id(),
                society_id=uow.society_id,
                account_id=plan.account_id,
                source_type=source.type,
                source_id=source.id,
                reference=source.reference,
                fund_id=books.general.id,
                amount=plan.left,
                entry_id=entry_id,
                entered_on=source.entered_on,
                credit_id=credit.id,
                created_at=clock.now(),
            )
        )
    uow.session.flush()
    return credit


def _use(
    uow: SocietyUnitOfWork, advance_id: uuid.UUID, kind: str, amount: Decimal, credit_id: uuid.UUID
) -> None:
    uow.session.add(
        AdvanceUse(
            id=new_id(),
            society_id=uow.society_id,
            advance_id=advance_id,
            kind=kind,
            amount=amount,
            credit_id=credit_id,
        )
    )


# Advances


def apply_advances(uow: SocietyUnitOfWork, clock: Clock, account_id: uuid.UUID, day: date) -> None:
    """Settles dues with what was paid in advance. The caller holds the account."""
    waiting = [one for one in advances_of(uow, [account_id]) if one.left > 0]
    if not waiting:
        return
    books = Books(uow)
    for one in waiting:
        plan = plan_credit(uow, account_id, one.left, day)
        used = one.left - plan.left
        if not used:
            return
        plan = CreditPlan(account_id, used, plan.settled, plan.policy_id)
        credit_id = new_id()
        entry = post(
            uow,
            clock,
            Posting(
                entry_type=EntryType.ORDINARY,
                entry_date=day,
                narration="Advance used for dues",
                lines=[
                    Line(
                        books.system[SystemKey.ADVANCES_RECEIVED].id,
                        one.advance.fund_id,
                        debit=used,
                        sub_ledger=on_account(account_id),
                    ),
                    *plan.lines(books),
                ],
                source_type="billing.advance",
                source_id=one.advance.id,
                purpose=f"apply/{credit_id}",
                prepared_by=None,
                reference=one.advance.reference,
            ),
        )
        source = CreditSource("advance", one.advance.id, one.advance.reference, day, day)
        record_credit(uow, clock, books, plan, source, entry.id)


# Taking a credit back


@dataclass(frozen=True)
class Undoing:
    credits: Sequence[Credit]
    # The debit side of the entry.
    lines: Sequence[Line]


def prepare_undoing(
    uow: SocietyUnitOfWork,
    clock: Clock,
    source_type: str,
    source_ids: Collection[uuid.UUID],
    day: date,
) -> Undoing:
    """First takes back whatever an advance from this credit has settled since then. The caller
    holds the accounts, posts the lines, and calls `finish_undoing`."""
    books = Books(uow)
    credits = uow.session.scalars(
        select(Credit)
        .where(
            Credit.society_id == uow.society_id,
            Credit.source_type == source_type,
            Credit.source_id.in_(source_ids),
            Credit.reverses_id.is_(None),
        )
        .order_by(Credit.id)
    ).all()
    lines: list[Line] = []
    for credit in credits:
        advance = _advance_of(uow, credit.id)
        if advance is not None:
            _release(uow, clock, books, advance, day)
        lines += _undoing_lines(uow, books, credit, advance)
    return Undoing(credits, lines)


def finish_undoing(
    uow: SocietyUnitOfWork, clock: Clock, undoing: Undoing, day: date, entry_id: uuid.UUID
) -> None:
    for credit in undoing.credits:
        _record_reversal(uow, clock, credit, day, entry_id, _advance_of(uow, credit.id))


def _advance_of(uow: SocietyUnitOfWork, credit_id: uuid.UUID) -> Advance | None:
    return uow.session.scalar(
        select(Advance).where(Advance.society_id == uow.society_id, Advance.credit_id == credit_id)
    )


def _release(
    uow: SocietyUnitOfWork, clock: Clock, books: Books, advance: Advance, day: date
) -> None:
    applied = uow.session.scalars(
        select(Credit)
        .where(
            Credit.society_id == uow.society_id,
            Credit.source_type == "advance",
            Credit.source_id == advance.id,
        )
        .order_by(Credit.id.desc())
    ).all()
    undone = {one.reverses_id for one in applied if one.reverses_id}
    for credit in applied:
        if credit.reverses_id or credit.id in undone:
            continue
        entry = post(
            uow,
            clock,
            Posting(
                entry_type=EntryType.ORDINARY,
                entry_date=day,
                narration="Advance taken back from dues",
                lines=[
                    *_undoing_lines(uow, books, credit, None),
                    Line(
                        books.system[SystemKey.ADVANCES_RECEIVED].id,
                        advance.fund_id,
                        credit=credit.amount,
                        sub_ledger=on_account(credit.account_id),
                    ),
                ],
                source_type="billing.advance",
                source_id=advance.id,
                purpose=f"release/{credit.id}",
                prepared_by=None,
                reference=advance.reference,
            ),
        )
        _record_reversal(uow, clock, credit, day, entry.id, None)


def _settled_by(uow: SocietyUnitOfWork, credit_id: uuid.UUID) -> list[Settled]:
    return [
        Settled(row.component_id, row.fund_id, row.amount)
        for row in uow.session.execute(
            select(Allocation.component_id, OpenItemComponent.fund_id, Allocation.amount)
            .join(
                OpenItemComponent,
                (OpenItemComponent.society_id == Allocation.society_id)
                & (OpenItemComponent.id == Allocation.component_id),
            )
            .where(Allocation.society_id == uow.society_id, Allocation.credit_id == credit_id)
        )
    ]


def _undoing_lines(
    uow: SocietyUnitOfWork, books: Books, credit: Credit, advance: Advance | None
) -> list[Line]:
    of = on_account(credit.account_id)
    lines = [
        Line(books.system[SystemKey.MEMBER_RECEIVABLES].id, fund_id, debit=amount, sub_ledger=of)
        for fund_id, amount in _by_fund(_settled_by(uow, credit.id)).items()
    ]
    if advance is not None:
        account = books.system[SystemKey.ADVANCES_RECEIVED].id
        lines.append(Line(account, advance.fund_id, debit=advance.amount, sub_ledger=of))
    return lines


def _record_reversal(
    uow: SocietyUnitOfWork,
    clock: Clock,
    credit: Credit,
    day: date,
    entry_id: uuid.UUID,
    advance: Advance | None,
) -> None:
    """Counts from the same day as the credit, as if that had never been."""
    reversal = Credit(
        id=new_id(),
        society_id=uow.society_id,
        account_id=credit.account_id,
        source_type=credit.source_type,
        source_id=credit.source_id,
        reference=credit.reference,
        amount=-credit.amount,
        effective_on=credit.effective_on,
        entered_on=day,
        reverses_id=credit.id,
        policy_id=credit.policy_id,
        entry_id=entry_id,
        created_at=clock.now(),
    )
    uow.session.add(reversal)
    uow.session.flush()
    uow.session.add_all(
        Allocation(
            id=new_id(),
            society_id=uow.society_id,
            credit_id=reversal.id,
            component_id=one.component_id,
            amount=-one.amount,
        )
        for one in _settled_by(uow, credit.id)
    )
    if credit.source_type == "advance":
        _use(uow, credit.source_id, "applied", -credit.amount, reversal.id)
    elif advance is not None:
        _use(uow, advance.id, "taken_back", advance.amount, reversal.id)
    uow.session.flush()
