"""The society's accounts at its banks, and what every use case about them shares."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import Select, exists, func, select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid
from app.core.records import apply, created, get_row, touch
from app.modules.accounting.public import (
    ZERO,
    Books,
    MoneyItem,
    money_balance,
    money_items,
)
from app.modules.audit.public import Change, record_audit
from app.modules.payments.infrastructure.bank_tables import (
    BankAccount,
    BankStatement,
    CarriedItem,
    MatchLine,
    Reconciliation,
    ReconciliationMatch,
    StatementLine,
)
from app.shared.dates import india_date

READ_BANK = "payments.statement.read"
IMPORT = "payments.statement.import"
PREPARE = "payments.reconciliation.prepare"
COMPLETE = "payments.reconciliation.complete"


# A movement that the books know: from the journal, or carried from the old books.
type Item = MoneyItem | CarriedItem


class AccountKnown(Conflict):
    code = "payments.bank_account_known"
    title = "This bank account was added already"


class AlreadyMatched(Conflict):
    code = "payments.already_matched"
    title = "One of these is matched already, or is no longer there"


class Reconciled(Conflict):
    code = "payments.already_reconciled"
    title = "This time is confirmed. Open the reconciliation again first"


def refuse(field: str, code: str, message: str) -> Invalid:
    return Invalid(fields=[FieldError(field, code, message)])


def add_bank_account(
    uow: SocietyUnitOfWork,
    clock: Clock,
    ledger_account_id: uuid.UUID,
    bank_name: str,
    number_end: str,
) -> BankAccount:
    uow.authorise(IMPORT)
    account = Books(uow).accounts.get(ledger_account_id)
    if account is None or account.money != "bank":
        raise refuse("body.ledger_account_id", "wrong_account", "Choose a bank account")
    uow.lock(f"bank-account:{ledger_account_id}")
    if uow.session.scalar(
        select(BankAccount.id).where(
            BankAccount.society_id == uow.society_id,
            BankAccount.ledger_account_id == ledger_account_id,
        )
    ):
        raise AccountKnown
    row = BankAccount(
        **created(uow, clock),
        ledger_account_id=ledger_account_id,
        bank_name=bank_name,
        number_end=number_end.upper(),
    )
    uow.session.add(row)
    uow.session.flush()
    audit(uow, clock, "bank_account.added", row, {"bank": bank_name, "number_end": number_end})
    return row


def change_bank_account(
    uow: SocietyUnitOfWork,
    clock: Clock,
    account_id: uuid.UUID,
    bank_name: str,
    number_end: str,
    version: int,
) -> BankAccount:
    uow.authorise(IMPORT)
    row = hold(uow, account_id)
    touch(uow, clock, row, version)
    apply(row, {"bank_name": bank_name, "number_end": number_end.upper()})
    uow.session.flush()
    audit(uow, clock, "bank_account.changed", row, {"bank": bank_name, "number_end": number_end})
    return row


# What the other use cases need


def hold(uow: SocietyUnitOfWork, account_id: uuid.UUID) -> BankAccount:
    """One person at a time works on one account. This lock comes before all others."""
    return get_row(uow, BankAccount, account_id, lock=True)


def statements_of(uow: SocietyUnitOfWork, account_id: uuid.UUID) -> Sequence[BankStatement]:
    """The earliest first."""
    return uow.session.scalars(
        select(BankStatement)
        .where(
            BankStatement.society_id == uow.society_id,
            BankStatement.bank_account_id == account_id,
            BankStatement.removed_at.is_(None),
        )
        .order_by(BankStatement.from_on, BankStatement.id)
    ).all()


def bank_balance(
    uow: SocietyUnitOfWork, account_id: uuid.UUID, opening: Decimal, until: date
) -> Decimal:
    moved = uow.session.scalar(
        select(func.sum(StatementLine.amount)).where(
            StatementLine.society_id == uow.society_id,
            StatementLine.bank_account_id == account_id,
            StatementLine.removed_at.is_(None),
            StatementLine.booked_on <= until,
        )
    )
    return opening + (moved or ZERO)


def reconciled_until(uow: SocietyUnitOfWork, account_id: uuid.UUID) -> date | None:
    return uow.session.scalar(
        select(func.max(Reconciliation.as_of)).where(
            Reconciliation.society_id == uow.society_id,
            Reconciliation.bank_account_id == account_id,
            Reconciliation.status == "completed",
        )
    )


def start_of(uow: SocietyUnitOfWork, account_id: uuid.UUID) -> ReconciliationMatch | None:
    """What says how the two sides stood when the statements began."""
    return uow.session.scalar(
        select(ReconciliationMatch).where(
            ReconciliationMatch.society_id == uow.society_id,
            ReconciliationMatch.bank_account_id == account_id,
            ReconciliationMatch.how == "start",
            ReconciliationMatch.undone_at.is_(None),
        )
    )


def matched_journal_lines(uow: SocietyUnitOfWork) -> Select[uuid.UUID]:
    return select(func.coalesce(MatchLine.journal_line_id)).where(
        MatchLine.society_id == uow.society_id,
        MatchLine.undone_at.is_(None),
        MatchLine.journal_line_id.is_not(None),
    )


def open_items(
    uow: SocietyUnitOfWork, account: BankAccount, until: date | None = None
) -> list[MoneyItem]:
    """What the books have and no statement line belongs to yet."""
    return money_items(
        uow, account.ledger_account_id, until=until, outside=matched_journal_lines(uow)
    )


def open_lines(
    uow: SocietyUnitOfWork, account_id: uuid.UUID, until: date | None = None
) -> Sequence[StatementLine]:
    query = unmatched_lines(uow, account_id)
    if until is not None:
        query = query.where(StatementLine.booked_on <= until)
    return uow.session.scalars(query.order_by(StatementLine.booked_on, StatementLine.id)).all()


def lines_of_account(uow: SocietyUnitOfWork, account_id: uuid.UUID) -> Select[StatementLine]:
    return select(StatementLine).where(
        StatementLine.society_id == uow.society_id,
        StatementLine.bank_account_id == account_id,
        StatementLine.removed_at.is_(None),
    )


def unmatched_lines(uow: SocietyUnitOfWork, account_id: uuid.UUID) -> Select[StatementLine]:
    return lines_of_account(uow, account_id).where(
        ~exists().where(
            MatchLine.society_id == uow.society_id,
            MatchLine.statement_line_id == StatementLine.id,
            MatchLine.undone_at.is_(None),
        )
    )


def open_carried(
    uow: SocietyUnitOfWork, account_id: uuid.UUID, until: date | None = None
) -> Sequence[CarriedItem]:
    query = select(CarriedItem).where(
        CarriedItem.society_id == uow.society_id,
        CarriedItem.bank_account_id == account_id,
        CarriedItem.removed_at.is_(None),
        ~exists().where(
            MatchLine.society_id == uow.society_id,
            MatchLine.carried_item_id == CarriedItem.id,
            MatchLine.undone_at.is_(None),
        ),
    )
    if until is not None:
        query = query.where(CarriedItem.dated_on <= until)
    return uow.session.scalars(query.order_by(CarriedItem.dated_on, CarriedItem.id)).all()


def everything_open(
    uow: SocietyUnitOfWork, account: BankAccount, until: date | None = None
) -> list[Item]:
    found: list[Item] = list(open_items(uow, account, until))
    found += open_carried(uow, account.id, until)
    return found


# The overview


@dataclass(frozen=True)
class AccountShown:
    ledger_account_id: uuid.UUID
    code: str
    name: str
    # Nothing, until somebody says which account at which bank this is.
    account: BankAccount | None
    book_balance: Decimal
    bank_balance: Decimal | None = None
    # The time that the statements cover.
    since: date | None = None
    until: date | None = None
    lines_open: int = 0
    items_open: int = 0
    # Nothing, as long as there are no statements.
    started: bool | None = None
    reconciled_until: date | None = None
    # A reconciliation waits for the treasurer.
    waiting: uuid.UUID | None = None


def list_bank_accounts(uow: SocietyUnitOfWork, clock: Clock) -> list[AccountShown]:
    """Every bank account of the books, also those without statements."""
    uow.authorise(READ_BANK)
    known = {
        row.ledger_account_id: row
        for row in uow.session.scalars(
            select(BankAccount).where(BankAccount.society_id == uow.society_id)
        )
    }
    return [
        _show(uow, clock, row.id, row.code, row.name, known.get(row.id))
        for row in Books(uow).accounts.values()
        if row.money == "bank" and (row.active or row.id in known)
    ]


def read_bank_account(uow: SocietyUnitOfWork, clock: Clock, account_id: uuid.UUID) -> AccountShown:
    uow.authorise(READ_BANK)
    return show_bank_account(uow, clock, get_row(uow, BankAccount, account_id))


def show_bank_account(uow: SocietyUnitOfWork, clock: Clock, row: BankAccount) -> AccountShown:
    ledger = Books(uow).accounts[row.ledger_account_id]
    return _show(uow, clock, ledger.id, ledger.code, ledger.name, row)


def _show(
    uow: SocietyUnitOfWork,
    clock: Clock,
    ledger_id: uuid.UUID,
    code: str,
    name: str,
    row: BankAccount | None,
) -> AccountShown:
    books = money_balance(uow, ledger_id, india_date(clock.now()))
    if row is None:
        return AccountShown(ledger_id, code, name, None, books)
    statements = statements_of(uow, row.id)
    if not statements:
        return AccountShown(ledger_id, code, name, row, books)
    until = max(one.until_on for one in statements)
    start = start_of(uow, row.id)
    return AccountShown(
        ledger_id,
        code,
        name,
        row,
        books,
        bank_balance(uow, row.id, statements[0].opening, until),
        statements[0].from_on,
        until,
        uow.session.scalar(
            select(func.count()).select_from(unmatched_lines(uow, row.id).subquery())
        )
        or 0,
        # Before the start is said, everything since the books began would count.
        sum(not one.opening for one in open_items(uow, row)) + len(open_carried(uow, row.id))
        if start
        else 0,
        start is not None,
        reconciled_until(uow, row.id),
        uow.session.scalar(
            select(Reconciliation.id).where(
                Reconciliation.society_id == uow.society_id,
                Reconciliation.bank_account_id == row.id,
                Reconciliation.status == "submitted",
            )
        ),
    )


def audit(
    uow: SocietyUnitOfWork,
    clock: Clock,
    what: str,
    row: BankAccount | BankStatement | ReconciliationMatch | Reconciliation,
    values: dict[str, str | int | Decimal | date | None],
    reason: str | None = None,
) -> None:
    record_audit(
        uow,
        clock,
        action=f"payments.{what}",
        object_type=row.__table__.fullname,  # type: ignore[attr-defined]
        object_id=row.id,
        changes={
            name: Change(None, None if value is None else str(value))
            for name, value in values.items()
        },
        reason=reason,
    )
