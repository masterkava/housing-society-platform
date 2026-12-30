"""Explains the difference between the bank's balance and the books, and has it confirmed."""

import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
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
    CheckResult,
    MoneyItem,
    SecondPersonNeeded,
    money_balance,
    money_items,
)
from app.modules.identity.public import require_recent_second_factor
from app.modules.payments.application.bank_accounts import (
    COMPLETE,
    PREPARE,
    READ_BANK,
    AlreadyMatched,
    Item,
    Reconciled,
    audit,
    bank_balance,
    everything_open,
    hold,
    matched_journal_lines,
    open_carried,
    open_lines,
    reconciled_until,
    refuse,
    start_of,
    statements_of,
)
from app.modules.payments.application.matching import (
    ItemShown,
    items_before,
    show_items,
    take_match_back,
    write_match,
)
from app.modules.payments.infrastructure.bank_tables import (
    BankAccount,
    CarriedItem,
    MatchLine,
    Reconciliation,
    ReconciliationMatch,
    StatementLine,
)
from app.shared.identifiers import new_id
from app.shared.pagination import Page, encode_cursor


class StartMissing(Conflict):
    code = "payments.start_missing"
    title = "Say first how the bank and the books stood when the statements began"


class StartDiffers(Conflict):
    code = "payments.start_differs"
    title = "The two balances at the start still differ"


class FiguresChanged(Conflict):
    code = "payments.figures_changed"
    title = "Something has changed since this was prepared. Send it back and prepare it again"


class NotInThisState(Conflict):
    code = "payments.reconciliation_not_in_this_state"
    title = "This reconciliation is no longer in a state that allows this"


class OneIsWaiting(Conflict):
    code = "payments.reconciliation_waiting"
    title = "Another reconciliation of this account waits for a decision"


# How it stood at the beginning


@dataclass(frozen=True)
class Carried:
    """Not at the bank yet, and part of the balance that the old books brought."""

    on: date
    amount: Decimal
    description: str
    reference: str | None = None


@dataclass(frozen=True)
class StartShown:
    on: date
    bank_balance: Decimal
    book_balance: Decimal
    # Of the books, what had not reached the bank.
    on_the_way: Decimal
    difference: Decimal
    # What the books had before that day, the latest first, without the balance of the old books.
    # Those that are matched later are on the way already.
    items: Sequence[ItemShown]


def examine_start(
    uow: SocietyUnitOfWork,
    account_id: uuid.UUID,
    waiting: Collection[uuid.UUID],
    carried: Sequence[Carried],
) -> StartShown:
    uow.authorise(READ_BANK)
    account = get_row(uow, BankAccount, account_id)
    if start_of(uow, account.id):
        raise AlreadyMatched
    shown, _ = _start(uow, account, waiting, carried)
    return shown


def _start(
    uow: SocietyUnitOfWork,
    account: BankAccount,
    waiting: Collection[uuid.UUID],
    carried: Sequence[Carried],
) -> tuple[StartShown, list[MoneyItem]]:
    statements = statements_of(uow, account.id)
    if not statements:
        raise StartMissing
    on, bank = statements[0].from_on, statements[0].opening
    before = items_before(uow, account, on)
    if any(one.id in waiting and one.opening for one in before) or not (
        set(waiting) <= {one.id for one in before}
    ):
        raise AlreadyMatched
    if any(one.amount == 0 or one.on > on for one in carried):
        raise refuse("body.carried", "before_the_start", "Enter an amount, and a day before")
    settled = [one for one in before if one.id not in waiting]
    # Matched to a line of the statement already, and so on the way at the start.
    matched = _matched_before(uow, account, on)
    books = sum((one.amount for one in before), matched)
    left = sum((one.amount for one in settled), ZERO) - sum((one.amount for one in carried), ZERO)
    items = show_items(uow, [one for one in before if not one.opening])
    shown = StartShown(on, bank, books, books - left, bank - left, items[::-1])
    return shown, settled


def _matched_before(uow: SocietyUnitOfWork, account: BankAccount, on: date) -> Decimal:
    matched = matched_journal_lines(uow)
    items = money_items(uow, account.ledger_account_id, until=on, among=matched)
    return sum((one.amount for one in items if one.on < on), ZERO)


def set_start(
    uow: SocietyUnitOfWork,
    clock: Clock,
    account_id: uuid.UUID,
    waiting: Collection[uuid.UUID],
    carried: Sequence[Carried],
) -> None:
    uow.authorise(PREPARE)
    account = hold(uow, account_id)
    if start_of(uow, account.id):
        raise AlreadyMatched
    shown, settled = _start(uow, account, waiting, carried)
    if shown.difference != 0:
        raise StartDiffers
    uow.session.add_all(
        CarriedItem(
            id=new_id(),
            society_id=uow.society_id,
            bank_account_id=account.id,
            dated_on=one.on,
            amount=one.amount,
            description=one.description,
            reference=one.reference,
            created_at=clock.now(),
            created_by=uow.context.actor.user_id,
        )
        for one in carried
    )
    uow.session.flush()
    # The old balance holds what was carried, so the start counts it on the bank's side too.
    opening = shown.bank_balance + sum((one.amount for one in carried), ZERO)
    match = write_match(uow, clock, account, "start", [], settled, opening)
    audit(
        uow, clock, "bank_start.set", match,
        {"on": shown.on, "bank": shown.bank_balance, "books": shown.book_balance},
    )  # fmt: skip


def undo_start(uow: SocietyUnitOfWork, clock: Clock, account_id: uuid.UUID) -> None:
    uow.authorise(PREPARE)
    account = hold(uow, account_id)
    start = start_of(uow, account.id)
    if start is None:
        raise StartMissing
    every = uow.session.scalar(
        select(func.count()).where(
            CarriedItem.society_id == uow.society_id,
            CarriedItem.bank_account_id == account.id,
            CarriedItem.removed_at.is_(None),
        )
    )
    if len(open_carried(uow, account.id)) != every:
        raise AlreadyMatched
    take_match_back(uow, clock, start)
    uow.session.execute(
        update(CarriedItem)
        .where(
            CarriedItem.society_id == uow.society_id,
            CarriedItem.bank_account_id == account.id,
            CarriedItem.removed_at.is_(None),
        )
        .values(removed_at=clock.now())
    )


# The two balances of a day


@dataclass(frozen=True)
class Outstanding:
    on: date
    text: str
    who: str | None
    reference: str | None
    amount: Decimal
    entry_id: uuid.UUID | None = None


@dataclass(frozen=True)
class Part:
    rows: Sequence[Outstanding]
    total: Decimal


@dataclass(frozen=True)
class Figures:
    as_of: date
    book_balance: Decimal
    # In the books, and not at the bank on that day.
    not_received: Part
    not_paid: Part
    # At the bank, and not in the books on that day.
    only_in: Part
    only_out: Part
    bank_balance: Decimal
    difference: Decimal
    # Lines of the statement that belong to nothing at all, even later.
    unexplained: int


def read_figures(uow: SocietyUnitOfWork, account_id: uuid.UUID, as_of: date) -> Figures:
    uow.authorise(READ_BANK)
    return _figures(uow, get_row(uow, BankAccount, account_id), as_of)


def _figures(
    uow: SocietyUnitOfWork, account: BankAccount, as_of: date, field: str = "query.as_of"
) -> Figures:
    statements = statements_of(uow, account.id)
    if (
        not statements
        or as_of < statements[0].from_on
        or as_of > max(one.until_on for one in statements)
    ):
        raise refuse(field, "no_statement", "There is no statement for this day")
    books = money_balance(uow, account.ledger_account_id, as_of)
    bank = bank_balance(uow, account.id, statements[0].opening, as_of)
    alone = open_lines(uow, account.id, as_of)
    # A match with a part after that day was not complete on it.
    later = select(MatchLine.match_id).where(
        MatchLine.society_id == uow.society_id,
        MatchLine.undone_at.is_(None),
        MatchLine.dated_on > as_of,
        MatchLine.match_id.in_(
            select(ReconciliationMatch.id).where(
                ReconciliationMatch.society_id == uow.society_id,
                ReconciliationMatch.bank_account_id == account.id,
            )
        ),
    )
    half = uow.session.scalars(
        select(MatchLine).where(
            MatchLine.society_id == uow.society_id,
            MatchLine.undone_at.is_(None),
            MatchLine.dated_on <= as_of,
            MatchLine.match_id.in_(later),
        )
    ).all()
    half_in_books = select(func.coalesce(MatchLine.journal_line_id)).where(
        MatchLine.society_id == uow.society_id,
        MatchLine.id.in_([one.id for one in half]),
        MatchLine.journal_line_id.is_not(None),
    )
    items: list[Item] = [
        *everything_open(uow, account, as_of),
        *money_items(uow, account.ledger_account_id, until=as_of, among=half_in_books),
    ]
    items += uow.session.scalars(
        select(CarriedItem).where(
            CarriedItem.society_id == uow.society_id,
            CarriedItem.id.in_({one.carried_item_id for one in half if one.carried_item_id}),
        )
    )
    lines = [
        *alone,
        *uow.session.scalars(
            select(StatementLine).where(
                StatementLine.society_id == uow.society_id,
                StatementLine.id.in_({one.statement_line_id for one in half}),
            )
        ),
    ]
    in_books = [
        Outstanding(one.on, one.text, one.who, one.reference, one.amount, one.entry_id)
        for one in show_items(uow, items)
    ]
    at_bank = [
        Outstanding(one.booked_on, one.description, None, one.reference, one.amount)
        for one in sorted(lines, key=lambda one: (one.booked_on, one.id))
    ]
    not_received, not_paid = _part(in_books, into=True), _part(in_books, into=False)
    only_in, only_out = _part(at_bank, into=True), _part(at_bank, into=False)
    explained = books - not_received.total + not_paid.total + only_in.total - only_out.total
    return Figures(
        as_of, books, not_received, not_paid, only_in, only_out, bank, bank - explained, len(alone)
    )


def _part(rows: Sequence[Outstanding], *, into: bool) -> Part:
    """Amounts without a sign. Which way the money goes is said by the part."""
    chosen = [
        Outstanding(one.on, one.text, one.who, one.reference, abs(one.amount), one.entry_id)
        for one in rows
        if (one.amount > 0) == into
    ]
    return Part(chosen, sum((one.amount for one in chosen), ZERO))


_PARTS = ("not_received", "not_paid", "only_in", "only_out")


def _store(figures: Figures) -> dict[str, Any]:
    return {
        "unexplained": figures.unexplained,
        **{
            name: {
                "total": f"{part.total:.2f}",
                "rows": [
                    {
                        "on": str(one.on),
                        "text": one.text,
                        "who": one.who,
                        "reference": one.reference,
                        "amount": f"{one.amount:.2f}",
                        "entry_id": str(one.entry_id) if one.entry_id else None,
                    }
                    for one in part.rows
                ],
            }
            for name in _PARTS
            for part in [getattr(figures, name)]
        },
    }


def stored_figures(row: Reconciliation) -> Figures:
    """As it was when it was prepared."""

    def part(name: str) -> Part:
        kept = row.figures[name]
        return Part(
            [
                Outstanding(
                    date.fromisoformat(one["on"]),
                    one["text"],
                    one["who"],
                    one["reference"],
                    Decimal(one["amount"]),
                    uuid.UUID(one["entry_id"]) if one["entry_id"] else None,
                )
                for one in kept["rows"]
            ],
            Decimal(kept["total"]),
        )

    parts = {name: part(name) for name in _PARTS}
    return Figures(
        as_of=row.as_of,
        book_balance=row.book_balance,
        bank_balance=row.bank_balance,
        difference=ZERO,
        unexplained=row.figures["unexplained"],
        **parts,
    )


# Having it confirmed


def submit_reconciliation(
    uow: SocietyUnitOfWork, clock: Clock, account_id: uuid.UUID, as_of: date, note: str | None
) -> Reconciliation:
    uow.authorise(PREPARE)
    account = hold(uow, account_id)
    if _waiting(uow, account.id):
        raise OneIsWaiting
    locked = reconciled_until(uow, account.id)
    if locked and as_of <= locked:
        raise Reconciled
    if start_of(uow, account.id) is None:
        raise StartMissing
    figures = _figures(uow, account, as_of, "body.as_of")
    if figures.difference != 0:
        # The start was right, so this means that something got past the rules.
        raise StartDiffers
    if figures.unexplained and not note:
        raise refuse("body.note", "say_why", "Say why these are not in the books")
    row = Reconciliation(
        **created(uow, clock),
        bank_account_id=account.id,
        as_of=as_of,
        book_balance=figures.book_balance,
        bank_balance=figures.bank_balance,
        figures=_store(figures),
        note=note,
        status="submitted",
    )
    uow.session.add(row)
    uow.session.flush()
    _audit(uow, clock, "submitted", row)
    return row


def _waiting(uow: SocietyUnitOfWork, account_id: uuid.UUID) -> uuid.UUID | None:
    return uow.session.scalar(
        select(Reconciliation.id).where(
            Reconciliation.society_id == uow.society_id,
            Reconciliation.bank_account_id == account_id,
            Reconciliation.status == "submitted",
        )
    )


def _in_state(
    uow: SocietyUnitOfWork, row_id: uuid.UUID, status: str
) -> tuple[BankAccount, Reconciliation]:
    account = hold(uow, get_row(uow, Reconciliation, row_id).bank_account_id)
    row = get_row(uow, Reconciliation, row_id, lock=True)
    if row.status != status:
        raise NotInThisState
    return account, row


def withdraw_reconciliation(
    uow: SocietyUnitOfWork, clock: Clock, row_id: uuid.UUID
) -> Reconciliation:
    uow.authorise(PREPARE)
    _, row = _in_state(uow, row_id, "submitted")
    row.status = "withdrawn"
    uow.session.flush()
    _audit(uow, clock, "withdrawn", row)
    return row


def return_reconciliation(
    uow: SocietyUnitOfWork, clock: Clock, row_id: uuid.UUID, reason: str
) -> Reconciliation:
    uow.authorise(COMPLETE)
    _, row = _in_state(uow, row_id, "submitted")
    if row.created_by == uow.context.actor.user_id:
        raise SecondPersonNeeded
    row.status, row.reason = "returned", reason
    uow.session.flush()
    _audit(uow, clock, "returned", row, reason)
    return row


def complete_reconciliation(
    uow: SocietyUnitOfWork, clock: Clock, row_id: uuid.UUID
) -> Reconciliation:
    """From now on nobody changes what it relies on."""
    uow.authorise(COMPLETE)
    require_recent_second_factor(uow, clock)
    account, row = _in_state(uow, row_id, "submitted")
    if row.created_by == uow.context.actor.user_id:
        raise SecondPersonNeeded
    now = _figures(uow, account, row.as_of)
    if (now.book_balance, now.bank_balance, _store(now)) != (
        row.book_balance,
        row.bank_balance,
        row.figures,
    ):
        raise FiguresChanged
    row.status = "completed"
    row.completed_at, row.completed_by = clock.now(), uow.context.actor.user_id
    uow.session.flush()
    later = select(MatchLine.match_id).where(
        MatchLine.society_id == uow.society_id,
        MatchLine.undone_at.is_(None),
        MatchLine.dated_on > row.as_of,
    )
    uow.session.execute(
        update(ReconciliationMatch)
        .where(
            ReconciliationMatch.society_id == uow.society_id,
            ReconciliationMatch.bank_account_id == account.id,
            ReconciliationMatch.undone_at.is_(None),
            ReconciliationMatch.reconciliation_id.is_(None),
            ReconciliationMatch.id.not_in(later),
        )
        .values(reconciliation_id=row.id)
    )
    _audit(uow, clock, "completed", row)
    return row


def reopen_reconciliation(
    uow: SocietyUnitOfWork, clock: Clock, row_id: uuid.UUID, reason: str
) -> Reconciliation:
    """If a match was wrong. Only the last one, because the later ones rely on it."""
    uow.authorise(COMPLETE)
    require_recent_second_factor(uow, clock)
    account, row = _in_state(uow, row_id, "completed")
    if row.as_of != reconciled_until(uow, account.id):
        raise NotInThisState
    if _waiting(uow, account.id):
        raise OneIsWaiting
    row.status, row.reason = "reopened", reason
    uow.session.execute(
        update(ReconciliationMatch)
        .where(
            ReconciliationMatch.society_id == uow.society_id,
            ReconciliationMatch.reconciliation_id == row.id,
        )
        .values(reconciliation_id=None)
    )
    uow.session.flush()
    _audit(uow, clock, "reopened", row, reason)
    return row


def _audit(
    uow: SocietyUnitOfWork,
    clock: Clock,
    what: str,
    row: Reconciliation,
    reason: str | None = None,
) -> None:
    values: dict[str, str | int | Decimal | date | None] = {
        "as_of": row.as_of,
        "books": row.book_balance,
        "bank": row.bank_balance,
    }
    audit(uow, clock, f"reconciliation.{what}", row, values, reason)


# Reading


@dataclass(frozen=True)
class ReconciliationShown:
    row: Reconciliation
    # The balance in the books of that day is another one now.
    books_changed: bool


def list_reconciliations(
    uow: SocietyUnitOfWork, account_id: uuid.UUID, cursor: str | None, limit: int
) -> Page[ReconciliationShown]:
    """The latest first."""
    uow.authorise(READ_BANK)
    get_row(uow, BankAccount, account_id)
    query = select(Reconciliation).where(
        Reconciliation.society_id == uow.society_id,
        Reconciliation.bank_account_id == account_id,
    )
    if cursor:
        query = query.where(Reconciliation.id < id_from_cursor(cursor))
    rows = uow.session.scalars(query.order_by(Reconciliation.id.desc()).limit(limit + 1)).all()
    shown = rows[:limit]
    # Only an open one shows this, so the list does not ask for every row.
    return Page(
        [ReconciliationShown(one, books_changed=False) for one in shown],
        encode_cursor(shown[-1].id) if len(rows) > limit else None,
    )


def read_reconciliation(uow: SocietyUnitOfWork, row_id: uuid.UUID) -> ReconciliationShown:
    uow.authorise(READ_BANK)
    return show_reconciliation(uow, get_row(uow, Reconciliation, row_id))


def show_reconciliation(uow: SocietyUnitOfWork, row: Reconciliation) -> ReconciliationShown:
    account = get_row(uow, BankAccount, row.bank_account_id)
    now = money_balance(uow, account.ledger_account_id, row.as_of)
    return ReconciliationShown(row, now != row.book_balance)


# For closing a month


def bank_accounts_confirmed(uow: SocietyUnitOfWork, until: date) -> CheckResult:
    """Whether the bank confirmed every account up to the end of the month. It only warns."""
    known = {
        row.ledger_account_id: row.id
        for row in uow.session.scalars(
            select(BankAccount).where(BankAccount.society_id == uow.society_id)
        )
    }
    for account in Books(uow).accounts.values():
        if account.money != "bank":
            continue
        done = known.get(account.id) and reconciled_until(uow, known[account.id])
        if (not done or done < until) and (
            account.id in known or money_balance(uow, account.id, until) != 0
        ):
            return CheckResult("bank_confirmed", False, account.name)
    return CheckResult("bank_confirmed", True)


def bank_matches_agree(uow: SocietyUnitOfWork) -> CheckResult:
    """Every match has the same amount on both sides."""
    signed = func.sum(MatchLine.amount).filter(MatchLine.statement_line_id.is_not(None))
    books = func.sum(MatchLine.amount).filter(MatchLine.statement_line_id.is_(None))
    found = uow.session.scalar(
        select(ReconciliationMatch.id)
        .outerjoin(
            MatchLine,
            (MatchLine.society_id == ReconciliationMatch.society_id)
            & (MatchLine.match_id == ReconciliationMatch.id)
            & MatchLine.undone_at.is_(None),
        )
        .where(
            ReconciliationMatch.society_id == uow.society_id,
            ReconciliationMatch.undone_at.is_(None),
        )
        .group_by(ReconciliationMatch.id, ReconciliationMatch.opening)
        .having(
            func.coalesce(signed, 0) + func.coalesce(ReconciliationMatch.opening, 0)
            != func.coalesce(books, 0)
        )
        .limit(1)
    )
    return CheckResult("bank_matches", found is None)
