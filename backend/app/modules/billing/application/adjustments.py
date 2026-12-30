"""Corrections to what a member owes: credit notes, debit notes, write-offs and transfers of
arrears. The accountant asks, the treasurer agrees, and for the last two another office as well.
A bill itself never changes.
"""

import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from fractions import Fraction
from typing import Any

from sqlalchemy import func, select, update

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict
from app.core.paging import id_from_cursor
from app.core.records import created, get_row
from app.modules.accounting.public import (
    ZERO,
    Books,
    EntryType,
    Line,
    PeriodNotOpen,
    PeriodStatus,
    Posting,
    SecondPersonNeeded,
    SystemKey,
    Treatment,
    add_months,
    find_period,
    post,
)
from app.modules.billing.application.common import (
    APPROVE_ADJUSTMENT,
    INVOICE,
    PREPARE_ADJUSTMENT,
    READ_ACCOUNTS,
    SECOND_ADJUSTMENT,
    audit,
    refuse,
)
from app.modules.billing.application.credits import (
    CreditPlan,
    CreditSource,
    on_account,
    record_credit,
)
from app.modules.billing.application.documents import (
    ROUNDING_NAME,
    NewNote,
    Part,
    Reduction,
    TaxDue,
    TaxTaken,
    add_credit_note,
    add_debit_note,
    correct_interest,
    credited_so_far,
    interest_part,
    tax_due,
    tax_part,
)
from app.modules.billing.application.interest_due import next_day, release_of_bill
from app.modules.billing.application.owed import Due, dues_of, lock_accounts
from app.modules.billing.application.settings import Policies, account_of
from app.modules.billing.domain.money import to_paisa
from app.modules.billing.domain.settling import Settled
from app.modules.billing.infrastructure.tables import (
    Adjustment,
    BilledPeriod,
    ChargeHead,
    InvoiceLine,
    OpenItem,
    OpenItemComponent,
    ReceivableAccount,
    TaxMonth,
)
from app.modules.identity.public import require_recent_second_factor
from app.modules.notifications.public import withdraw_messages
from app.shared.identifiers import new_id
from app.shared.pagination import Page, encode_cursor

NEEDS_TWO_OFFICES = frozenset({"write_off", "transfer"})


class AdjustmentNotOpen(Conflict):
    code = "billing.adjustment_not_open"
    title = "This correction is no longer in a state that allows this"


class AdjustmentOutdated(Conflict):
    code = "billing.adjustment_outdated"
    title = "What is owed has changed since this was prepared. Prepare it again"


@dataclass(frozen=True)
class AdjustmentDetails:
    """What is filled in depends on the kind."""

    kind: str
    account_id: uuid.UUID
    on: date
    reason: str
    # Credit note: which due and why.
    item_id: uuid.UUID | None = None
    cause: str | None = None
    # Credit note and write-off: how much of each component. A cancellation takes all.
    amounts: Mapping[uuid.UUID, Decimal] = field(default_factory=dict)
    # Debit note.
    head_id: uuid.UUID | None = None
    amount: Decimal = ZERO
    due_on: date | None = None
    # Transfer.
    item_ids: Sequence[uuid.UUID] = ()

    def store(self) -> dict[str, Any]:
        return {
            "item_id": str(self.item_id) if self.item_id else None,
            "cause": self.cause,
            "amounts": {str(key): f"{amount:.2f}" for key, amount in self.amounts.items()},
            "head_id": str(self.head_id) if self.head_id else None,
            "amount": f"{self.amount:.2f}",
            "due_on": str(self.due_on) if self.due_on else None,
            "item_ids": [str(one) for one in self.item_ids],
        }


def details_of(row: Adjustment) -> AdjustmentDetails:
    stored = row.details

    def key(name: str) -> uuid.UUID | None:
        return uuid.UUID(stored[name]) if stored[name] else None

    return AdjustmentDetails(
        kind=row.kind,
        account_id=row.account_id,
        on=row.on_date,
        reason=row.reason,
        item_id=key("item_id"),
        cause=stored["cause"],
        amounts={uuid.UUID(one): Decimal(amount) for one, amount in stored["amounts"].items()},
        head_id=key("head_id"),
        amount=Decimal(stored["amount"]),
        due_on=date.fromisoformat(stored["due_on"]) if stored["due_on"] else None,
        item_ids=[uuid.UUID(one) for one in stored["item_ids"]],
    )


# What it would do


@dataclass(frozen=True)
class _Work:
    """An adjustment, matched to what is owed now."""

    total: Decimal
    dues: Sequence[Due] = ()
    reductions: Sequence[Reduction] = ()
    tax_taken: TaxTaken | None = None
    parts: Sequence[Part] = ()
    tax_due: TaxDue | None = None
    to: ReceivableAccount | None = None


def _examine(
    uow: SocietyUnitOfWork, books: Books, account: ReceivableAccount, new: AdjustmentDetails
) -> _Work:
    period = find_period(uow, new.on, adjustment=False)
    if period is None or period.status != PeriodStatus.OPEN:
        raise PeriodNotOpen
    if new.kind == "debit_note":
        return _examine_debit(uow, books, account, new)
    dues = dues_of(uow, [account.id])
    if new.kind == "credit_note":
        return _examine_credit(uow, books, account, dues, new)
    if new.kind == "write_off":
        chosen = _chosen(dues, new.amounts)
        for due in chosen:
            if new.amounts[due.component.id] > due.unpaid:
                raise refuse("body.amounts", "more_than_unpaid", "Not more than is unpaid")
        return _Work(sum(new.amounts.values(), ZERO), chosen)
    to = uow.session.scalar(
        select(ReceivableAccount).where(
            ReceivableAccount.society_id == uow.society_id,
            ReceivableAccount.unit_id == account.unit_id,
            ReceivableAccount.kind == "member",
            ReceivableAccount.closed_to_bills_on.is_(None),
        )
    )
    if account.closed_to_bills_on is None or to is None:
        raise refuse("body.account_id", "not_sold", "Only dues of an earlier owner can move")
    wanted = set(new.item_ids)
    unpaid = [due for due in dues if due.item.id in wanted and due.unpaid > 0]
    if not wanted or {due.item.id for due in unpaid} != wanted:
        raise refuse("body.item_ids", "nothing_unpaid", "Choose unpaid dues")
    return _Work(sum((due.unpaid for due in unpaid), ZERO), unpaid, to=to)


def _chosen(dues: Sequence[Due], amounts: Mapping[uuid.UUID, Decimal]) -> list[Due]:
    chosen = [due for due in dues if due.component.id in amounts]
    if not amounts or len(chosen) != len(amounts) or min(amounts.values()) <= 0:
        raise refuse("body.amounts", "unknown_due", "Enter an amount for at least one due")
    return chosen


def _examine_debit(
    uow: SocietyUnitOfWork, books: Books, account: ReceivableAccount, new: AdjustmentDetails
) -> _Work:
    if new.head_id is None or new.amount <= 0:
        raise refuse("body.amount", "amount_needed", "Choose a charge and an amount")
    if new.due_on is None or new.due_on < new.on:
        raise refuse("body.due_on", "before_start", "Choose a later day")
    head = get_row(uow, ChargeHead, new.head_id)
    parts = [
        Part(
            "charge",
            head.name,
            head.fund_id,
            account_of(books, head),
            new.amount,
            head_id=head.id,
            bears_interest=head.bears_interest,
        )
    ]
    tax = None
    if head.counts_for_gst:
        policy = Policies(uow).on(new.on)
        tax = tax_due(uow, policy, account.unit_id, add_months(new.on, 0), 1, new.amount)
    if tax:
        # If this takes the month over the limit, the note also taxes the earlier bills of it.
        tax = tax.with_late()
        if tax.amount:
            parts.append(tax_part(books, tax.amount))
    return _Work(sum((one.amount for one in parts), ZERO), parts=parts, tax_due=tax)


def _examine_credit(
    uow: SocietyUnitOfWork,
    books: Books,
    account: ReceivableAccount,
    dues: Sequence[Due],
    new: AdjustmentDetails,
) -> _Work:
    of_item = [due for due in dues if due.item.id == new.item_id]
    if not of_item:
        raise refuse("body.item_id", "unknown_due", "Choose a due of this member")
    item = of_item[0].item
    credited = credited_so_far(uow, account.id)
    left = {
        due.component.id: due.component.amount - credited.get(due.component.id, ZERO)
        for due in of_item
    }
    if new.cause == "cancellation":
        if item.source_type not in ("invoice", "debit_note"):
            raise refuse("body.cause", "not_ours", "Only bills made here can be cancelled")
        amounts = {component_id: amount for component_id, amount in left.items() if amount > 0}
        if not amounts:
            raise refuse("body.item_id", "nothing_left", "All of it was taken off already")
    else:
        amounts = dict(new.amounts)
        for due in _chosen(of_item, amounts):
            if amounts[due.component.id] > left[due.component.id]:
                raise refuse("body.amounts", "more_than_charged", "Not more than was charged")
            if due.component.kind == "tax":
                raise refuse("body.amounts", "follows_the_charge", "Tax follows the charge")
    heads = _heads_that_count(uow, of_item)
    counted = sum(
        (
            amount
            for due in of_item
            if due.component.head_id in heads and (amount := amounts.get(due.component.id))
        ),
        ZERO,
    )
    taken = None
    if counted:
        taken, tax = _tax_of(uow, of_item, item.source_id, counted, left)
        if new.cause != "cancellation":
            amounts |= tax
    whole = new.cause == "cancellation" and credited.keys().isdisjoint(left)
    rounding = _rounding(uow, item) if whole else {}
    reductions = []
    for due in of_item:
        amount = amounts.get(due.component.id)
        if not amount:
            continue
        rounded = rounding.get(due.component.id, ZERO)
        reductions.append(Reduction(due, _back(books, due, amount - rounded)))
        if rounded:
            rounding_account = books.system[SystemKey.ROUNDING].id
            reductions.append(
                Reduction(
                    due,
                    Part(
                        "rounding",
                        ROUNDING_NAME,
                        due.component.fund_id,
                        rounding_account,
                        rounded,
                    ),
                )
            )
    return _Work(
        sum((one.part.amount for one in reductions), ZERO),
        of_item,
        reductions,
        taken,
    )


def _back(books: Books, due: Due, amount: Decimal) -> Part:
    """Where the amount was credited when it was charged."""
    component = due.component
    if component.kind == "interest":
        return interest_part(books, amount)
    if component.account_id is None:
        raise refuse("body.amounts", "only_write_off", "Dues from the old books are written off")
    if component.kind == "tax":
        return tax_part(books, amount)
    return Part(
        "charge", "Reduction", component.fund_id, component.account_id, amount, component.head_id
    )


def _heads_that_count(uow: SocietyUnitOfWork, dues: Sequence[Due]) -> set[uuid.UUID]:
    ids = {due.component.head_id for due in dues if due.component.head_id}
    return set(
        uow.session.scalars(
            select(ChargeHead.id).where(
                ChargeHead.society_id == uow.society_id,
                ChargeHead.id.in_(ids),
                ChargeHead.counts_for_gst,
            )
        )
    )


def _tax_of(
    uow: SocietyUnitOfWork,
    dues: Sequence[Due],
    document_id: uuid.UUID,
    counted: Decimal,
    left: Mapping[uuid.UUID, Decimal],
) -> tuple[TaxTaken | None, dict[uuid.UUID, Decimal]]:
    """The same part of the tax as of the charges that it was worked out from."""
    row = uow.session.execute(
        select(
            func.coalesce(func.sum(TaxMonth.counted), ZERO).label("counted"),
            func.coalesce(func.sum(TaxMonth.taxed), ZERO).label("taxed"),
        ).where(TaxMonth.society_id == uow.society_id, TaxMonth.document_id == document_id)
    ).one()
    if not row.counted:
        return None, {}
    part = min(Fraction(counted) / Fraction(row.counted), Fraction(1))
    tax = {
        due.component.id: amount
        for due in dues
        if due.component.kind == "tax"
        and (amount := min(to_paisa(Fraction(due.component.amount) * part), left[due.component.id]))
        > 0
    }
    return TaxTaken(document_id, counted, to_paisa(Fraction(row.taxed) * part)), tax


def _rounding(uow: SocietyUnitOfWork, item: OpenItem) -> dict[uuid.UUID, Decimal]:
    return {
        row.component_id: row.amount
        for row in uow.session.execute(
            select(InvoiceLine.component_id, InvoiceLine.amount).where(
                InvoiceLine.society_id == uow.society_id,
                InvoiceLine.invoice_id == item.source_id,
                InvoiceLine.kind == "rounding",
            )
        )
    }


# Asking


def prepare_adjustment(uow: SocietyUnitOfWork, clock: Clock, new: AdjustmentDetails) -> Adjustment:
    uow.authorise(PREPARE_ADJUSTMENT)
    account = get_row(uow, ReceivableAccount, new.account_id)
    work = _examine(uow, Books(uow), account, new)
    row = Adjustment(
        **created(uow, clock),
        kind=new.kind,
        account_id=account.id,
        on_date=new.on,
        details=new.store(),
        total=work.total,
        reason=new.reason,
        status="submitted",
        submitted_at=clock.now(),
        submitted_by=uow.context.actor.user_id,
    )
    uow.session.add(row)
    uow.session.flush()
    _audit(uow, clock, "prepared", row, new.reason)
    return row


def withdraw_adjustment(
    uow: SocietyUnitOfWork, clock: Clock, adjustment_id: uuid.UUID
) -> Adjustment:
    uow.authorise(PREPARE_ADJUSTMENT)
    row = _open(uow, adjustment_id, "submitted", "approved")
    row.status = "withdrawn"
    uow.session.flush()
    _audit(uow, clock, "withdrawn", row)
    return row


# Deciding


def approve_adjustment(
    uow: SocietyUnitOfWork, clock: Clock, adjustment_id: uuid.UUID
) -> Adjustment:
    uow.authorise(APPROVE_ADJUSTMENT)
    require_recent_second_factor(uow, clock)
    row = _hold(uow, adjustment_id, "submitted")
    _require_other_person(uow, row.created_by)
    row.decided_at, row.decided_by = clock.now(), uow.context.actor.user_id
    if row.kind in NEEDS_TWO_OFFICES:
        row.status = "approved"
    else:
        _carry_out(uow, clock, row)
    uow.session.flush()
    _audit(uow, clock, "approved", row)
    return row


def second_adjustment(uow: SocietyUnitOfWork, clock: Clock, adjustment_id: uuid.UUID) -> Adjustment:
    uow.authorise(SECOND_ADJUSTMENT)
    require_recent_second_factor(uow, clock)
    row = _hold(uow, adjustment_id, "approved")
    _require_other_person(uow, row.created_by, row.decided_by)
    row.seconded_at, row.seconded_by = clock.now(), uow.context.actor.user_id
    _carry_out(uow, clock, row)
    uow.session.flush()
    _audit(uow, clock, "seconded", row)
    return row


def reject_adjustment(
    uow: SocietyUnitOfWork,
    clock: Clock,
    adjustment_id: uuid.UUID,
    reason: str,
    permission: str = APPROVE_ADJUSTMENT,
) -> Adjustment:
    """Each office can say no when it is its turn. Whoever asked can prepare another one."""
    uow.authorise(permission)
    turn = "submitted" if permission == APPROVE_ADJUSTMENT else "approved"
    row = _open(uow, adjustment_id, turn)
    _require_other_person(uow, row.created_by)
    row.status, row.decision_reason = "rejected", reason
    if turn == "submitted":
        row.decided_at, row.decided_by = clock.now(), uow.context.actor.user_id
    else:
        row.seconded_at, row.seconded_by = clock.now(), uow.context.actor.user_id
    uow.session.flush()
    _audit(uow, clock, "rejected", row, reason)
    return row


def _require_other_person(uow: SocietyUnitOfWork, *others: uuid.UUID | None) -> None:
    if uow.context.actor.user_id in others:
        raise SecondPersonNeeded


def _hold(uow: SocietyUnitOfWork, adjustment_id: uuid.UUID, status: str) -> Adjustment:
    """The accounts first, like everywhere else."""
    row = get_row(uow, Adjustment, adjustment_id)
    account = get_row(uow, ReceivableAccount, row.account_id)
    of_flat = uow.session.scalars(
        select(ReceivableAccount.id).where(
            ReceivableAccount.society_id == uow.society_id,
            ReceivableAccount.unit_id == account.unit_id,
        )
    )
    lock_accounts(uow, {account.id, *(of_flat if row.kind == "transfer" else ())})
    return _open(uow, adjustment_id, status)


def _open(uow: SocietyUnitOfWork, adjustment_id: uuid.UUID, *statuses: str) -> Adjustment:
    row = get_row(uow, Adjustment, adjustment_id, lock=True)
    if row.status not in statuses:
        raise AdjustmentNotOpen
    return row


def _carry_out(uow: SocietyUnitOfWork, clock: Clock, row: Adjustment) -> None:
    books = Books(uow)
    account = get_row(uow, ReceivableAccount, row.account_id)
    new = details_of(row)
    work = _examine(uow, books, account, new)
    if work.total != row.total:
        raise AdjustmentOutdated
    if new.kind == "credit_note":
        row.note_id, row.entry_id = _credit(uow, clock, books, account, row, new, work)
    elif new.kind == "debit_note":
        row.note_id, row.entry_id = _debit(uow, clock, books, account, row, new, work)
    elif new.kind == "write_off":
        row.entry_id = _write_off(uow, clock, books, account, row, new, work)
    else:
        row.entry_id = _transfer(uow, clock, books, account, row, work)
    row.status = "posted"


def _credit(
    uow: SocietyUnitOfWork,
    clock: Clock,
    books: Books,
    account: ReceivableAccount,
    row: Adjustment,
    new: AdjustmentDetails,
    work: _Work,
) -> tuple[uuid.UUID, uuid.UUID]:
    item = work.dues[0].item
    note = add_credit_note(
        uow,
        clock,
        books,
        NewNote(
            account_id=account.id,
            cause=new.cause or "waiver",
            reason=row.reason,
            day=new.on,
            parts=[one.part for one in work.reductions],
            prepared_by=row.created_by,
        ),
        work.reductions,
        # What was wrong was never owed. What is waived was owed until now.
        effective_on=new.on if new.cause == "waiver" else item.due_on,
        tax=work.tax_taken,
    )
    if new.cause == "cancellation":
        release_of_bill(uow, clock, item.id)
        uow.session.execute(
            update(BilledPeriod)
            .where(
                BilledPeriod.society_id == uow.society_id,
                BilledPeriod.invoice_id == item.source_id,
                BilledPeriod.released_at.is_(None),
            )
            .values(released_at=clock.now())
        )
        withdraw_messages(uow, clock, INVOICE, item.source_id)
    correct_interest(uow, clock, account, new.on)
    return note.id, note.entry_id


def _debit(
    uow: SocietyUnitOfWork,
    clock: Clock,
    books: Books,
    account: ReceivableAccount,
    row: Adjustment,
    new: AdjustmentDetails,
    work: _Work,
) -> tuple[uuid.UUID, uuid.UUID]:
    if new.due_on is None:
        raise AdjustmentOutdated
    note = add_debit_note(
        uow,
        clock,
        books,
        NewNote(
            account_id=account.id,
            cause="charge",
            reason=row.reason,
            day=new.on,
            parts=work.parts,
            prepared_by=row.created_by,
        ),
        new.due_on,
        (account.unit_id, work.tax_due) if work.tax_due and account.unit_id else None,
    )
    return note.id, note.entry_id


def _write_off(
    uow: SocietyUnitOfWork,
    clock: Clock,
    books: Books,
    account: ReceivableAccount,
    row: Adjustment,
    new: AdjustmentDetails,
    work: _Work,
) -> uuid.UUID:
    settled = [
        Settled(due.component.id, due.component.fund_id, new.amounts[due.component.id])
        for due in work.dues
    ]
    lost: dict[tuple[uuid.UUID, uuid.UUID], Decimal] = defaultdict(lambda: ZERO)
    for one in settled:
        fund = books.funds[one.fund_id]
        # A fund that takes contributions directly also bears what never comes in.
        account_id = (
            fund.balance_account_id
            if fund.treatment == Treatment.DIRECT
            else books.system[SystemKey.BAD_DEBTS].id
        )
        lost[account_id, one.fund_id] += one.amount
    plan = CreditPlan(account.id, work.total, settled)
    entry = post(
        uow,
        clock,
        Posting(
            entry_type=EntryType.ORDINARY,
            entry_date=new.on,
            narration="Dues written off",
            lines=[
                *(
                    Line(account_id, fund_id, debit=amount)
                    for (account_id, fund_id), amount in lost.items()
                ),
                *plan.lines(books),
            ],
            source_type="billing.adjustment",
            source_id=row.id,
            purpose="post",
            prepared_by=row.created_by,
            reason=row.reason,
        ),
    )
    source = CreditSource("write_off", row.id, None, new.on, new.on)
    record_credit(uow, clock, books, plan, source, entry.id)
    return entry.id


def _transfer(
    uow: SocietyUnitOfWork,
    clock: Clock,
    books: Books,
    account: ReceivableAccount,
    row: Adjustment,
    work: _Work,
) -> uuid.UUID:
    """The buyer takes over the dues with their dates and components."""
    if work.to is None:
        raise AdjustmentOutdated
    to = work.to
    settled = [Settled(due.component.id, due.component.fund_id, due.unpaid) for due in work.dues]
    plan = CreditPlan(account.id, work.total, settled)
    old_side = plan.lines(books)
    new_side = [
        Line(line.account_id, line.fund_id, debit=line.credit, sub_ledger=on_account(to.id))
        for line in old_side
    ]
    entry = post(
        uow,
        clock,
        Posting(
            entry_type=EntryType.ORDINARY,
            entry_date=row.on_date,
            narration="Dues taken over by the new owner",
            lines=[*new_side, *old_side],
            source_type="billing.adjustment",
            source_id=row.id,
            purpose="post",
            prepared_by=row.created_by,
            reason=row.reason,
        ),
    )
    items: dict[uuid.UUID, list[Due]] = defaultdict(list)
    for due in work.dues:
        items[due.item.id].append(due)
    for dues in items.values():
        _copy_item(uow, clock, account, to, row, dues, entry.id)
    source = CreditSource("transfer", row.id, None, row.on_date, row.on_date)
    record_credit(uow, clock, books, plan, source, entry.id)
    return entry.id


def _copy_item(
    uow: SocietyUnitOfWork,
    clock: Clock,
    account: ReceivableAccount,
    to: ReceivableAccount,
    row: Adjustment,
    dues: Sequence[Due],
    entry_id: uuid.UUID,
) -> None:
    old = dues[0].item
    item = OpenItem(
        id=new_id(),
        society_id=uow.society_id,
        account_id=to.id,
        source_type="transfer",
        source_id=row.id,
        reference=old.reference,
        due_on=old.due_on,
        original_due_on=old.original_due_on,
        interest_known=old.interest_known,
        interest_from=next_day(uow, account, old),
        component_count=len(dues),
        total=sum((due.unpaid for due in dues), ZERO),
        entry_id=entry_id,
        entered_on=row.on_date,
        created_at=clock.now(),
    )
    uow.session.add(item)
    uow.session.flush()
    uow.session.add_all(
        OpenItemComponent(
            id=new_id(),
            society_id=uow.society_id,
            item_id=item.id,
            kind=due.component.kind,
            head_id=due.component.head_id,
            fund_id=due.component.fund_id,
            account_id=due.component.account_id,
            bears_interest=due.component.bears_interest,
            amount=due.unpaid,
        )
        for due in dues
    )
    uow.session.flush()


# Reading


def list_adjustments(
    uow: SocietyUnitOfWork,
    *,
    waiting: bool = False,
    cursor: str | None = None,
    limit: int = 50,
) -> Page[Adjustment]:
    """The latest first."""
    uow.authorise(READ_ACCOUNTS)
    query = select(Adjustment).where(Adjustment.society_id == uow.society_id)
    if waiting:
        query = query.where(Adjustment.status.in_(("submitted", "approved")))
    if cursor:
        query = query.where(Adjustment.id < id_from_cursor(cursor))
    rows = uow.session.scalars(query.order_by(Adjustment.id.desc()).limit(limit + 1)).all()
    shown = rows[:limit]
    return Page(shown, encode_cursor(shown[-1].id) if len(rows) > limit else None)


def _audit(
    uow: SocietyUnitOfWork, clock: Clock, what: str, row: Adjustment, reason: str | None = None
) -> None:
    values = {"kind": row.kind, "total": row.total, "account": row.account_id}
    audit(uow, clock, f"adjustment.{what}", "adjustment", row.id, values, reason)
