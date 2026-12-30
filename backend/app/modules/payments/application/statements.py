"""Statements of the bank come in as files, are compared with what is there, and never change."""

import uuid
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from datetime import date
from decimal import Decimal

from sqlalchemy import select, update

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid
from app.core.paging import id_from_cursor
from app.core.records import get_row
from app.modules.accounting.public import ZERO, years_of
from app.modules.payments.application.bank_accounts import (
    IMPORT,
    READ_BANK,
    AlreadyMatched,
    Reconciled,
    audit,
    hold,
    lines_of_account,
    reconciled_until,
    start_of,
    statements_of,
)
from app.modules.payments.application.matching import match_exact, start_if_equal
from app.modules.payments.domain.statement_files import (
    FileProblem,
    FileRead,
    Grid,
    Layout,
    find_titles,
    fingerprints,
    read_file,
)
from app.modules.payments.infrastructure.bank_tables import (
    BankAccount,
    BankStatement,
    MatchLine,
    StatementLine,
)
from app.shared.dates import india_date
from app.shared.identifiers import new_id
from app.shared.pagination import Page, encode_cursor


class StatementKnown(Conflict):
    code = "payments.statement_known"
    title = "Every line of this file is here already"


class NotTheLatest(Conflict):
    code = "payments.not_the_latest_statement"
    title = "Remove the statement that was added last first"


@dataclass(frozen=True)
class NewStatement:
    grid: Grid
    layout: Layout | None = None
    opening: Decimal | None = None
    closing: Decimal | None = None
    # The time that was asked for at the bank. Otherwise from the first line to the last.
    from_on: date | None = None
    until_on: date | None = None


@dataclass(frozen=True)
class Examined:
    read: FileRead
    from_on: date | None
    until_on: date | None
    # The place in `read.lines` of those that are not here yet, with their fingerprints.
    new: dict[int, str]
    problems: Sequence[FileProblem]


def examine_statement(
    uow: SocietyUnitOfWork, clock: Clock, account_id: uuid.UUID, new: NewStatement
) -> Examined:
    """What would happen with this file. Nothing is kept."""
    uow.authorise(IMPORT)
    return _examine(uow, clock, get_row(uow, BankAccount, account_id), new)


def _examine(
    uow: SocietyUnitOfWork, clock: Clock, account: BankAccount, new: NewStatement
) -> Examined:
    layout = new.layout
    if layout is None and account.layout and find_titles(new.grid, Layout(**account.layout)):
        layout = Layout(**account.layout)
    read = read_file(new.grid, layout, new.opening, new.closing)
    if read.problems or read.opening is None or read.closing is None:
        return Examined(read, new.from_on, new.until_on, {}, read.problems)
    from_on = new.from_on or read.lines[0].on
    until_on = new.until_on or read.lines[-1].on
    prints = fingerprints(str(account.id), read.lines)
    here = {row.fingerprint: row for row in uow.session.scalars(lines_of_account(uow, account.id))}
    fresh = {place: one for place, one in enumerate(prints) if one not in here}
    found = Examined(read, from_on, until_on, fresh, ())
    problem = _span_problem(uow, clock, found) or _place_problem(
        uow, account, found, [row for key, row in here.items() if key not in set(prints)], here
    )
    return replace(found, problems=[problem] if problem else [])


def _span_problem(uow: SocietyUnitOfWork, clock: Clock, found: Examined) -> FileProblem | None:
    first, last = found.read.lines[0].on, found.read.lines[-1].on
    books_start = min((one.starts_on for one in years_of(uow)), default=None)
    assert found.from_on  # noqa: S101
    assert found.until_on  # noqa: S101
    if found.from_on > first or found.until_on < last:
        return FileProblem("span_too_short", None, f"{first} {last}")
    if found.until_on > india_date(clock.now()):
        return FileProblem("in_future", None, str(found.until_on))
    if books_start is None or found.from_on < books_start:
        return FileProblem("before_books", None, str(books_start) if books_start else None)
    return None


def _place_problem(
    uow: SocietyUnitOfWork,
    account: BankAccount,
    found: Examined,
    others: Sequence[StatementLine],
    here: dict[str, StatementLine],
) -> FileProblem | None:
    """Whether the file continues what is here, without a gap and without saying it differently."""
    lines, from_on, until_on = found.read.lines, found.from_on, found.until_on
    assert from_on  # noqa: S101
    assert until_on  # noqa: S101
    assert found.read.opening is not None  # noqa: S101
    if not found.new:
        return FileProblem("nothing_new")
    before = statements_of(uow, account.id)
    if not before:
        return None
    fresh = [lines[place] for place in found.new]
    locked = reconciled_until(uow, account.id)
    if locked and any(one.on <= locked for one in fresh):
        return FileProblem("reconciled", None, str(locked))
    if from_on < before[0].from_on and start_of(uow, account.id):
        return FileProblem("before_start", None, str(before[0].from_on))
    # On its last day a file may have been made before the day was over.
    for one in before:
        if any(one.from_on <= line.on < one.until_on for line in fresh):
            return FileProblem("overlap_differs", None, f"{one.from_on} {one.until_on}")
    if any(from_on <= row.booked_on < until_on for row in others):
        return FileProblem("overlap_differs", None, f"{from_on} {until_on}")
    # Every opening balance has to follow from the first one.
    moved = [(row.booked_on, row.amount) for row in here.values()]
    moved += [(line.on, line.amount) for line in fresh]
    openings = [(one.from_on, one.opening) for one in before] + [(from_on, found.read.opening)]
    anchor = min(openings, key=lambda one: one[0])[1]
    for day, opening in sorted(openings):
        expected = sum((amount for on, amount in moved if on < day), anchor)
        if expected != opening:
            return FileProblem("gap", None, f"{day} {expected} {opening}")
    return None


@dataclass(frozen=True)
class Imported:
    statement: BankStatement
    # How many of its lines the program matched by itself.
    matched: int


def import_statement(
    uow: SocietyUnitOfWork, clock: Clock, account_id: uuid.UUID, new: NewStatement, file_name: str
) -> Imported:
    uow.authorise(IMPORT)
    account = hold(uow, account_id)
    found = _examine(uow, clock, account, new)
    read = found.read
    if any(one.code == "nothing_new" for one in found.problems):
        raise StatementKnown
    if found.problems:
        raise Invalid(
            fields=[
                FieldError("body.rows", one.code, one.detail or "This file cannot be used")
                for one in found.problems[:20]
            ]
        )
    assert found.from_on  # noqa: S101
    assert found.until_on  # noqa: S101
    assert read.layout  # noqa: S101
    statement = BankStatement(
        id=new_id(),
        society_id=uow.society_id,
        bank_account_id=account.id,
        file_name=file_name,
        from_on=found.from_on,
        until_on=found.until_on,
        opening=read.opening or ZERO,
        closing=read.closing or ZERO,
        line_count=len(read.lines),
        added=len(found.new),
        created_at=clock.now(),
        created_by=uow.context.actor.user_id,
    )
    uow.session.add(statement)
    uow.session.flush()
    uow.session.add_all(
        StatementLine(
            id=new_id(),
            society_id=uow.society_id,
            bank_account_id=account.id,
            statement_id=statement.id,
            booked_on=line.on,
            amount=line.amount,
            description=line.description,
            reference=line.reference,
            balance=line.balance,
            fingerprint=found.new[place],
        )
        for place, line in enumerate(read.lines)
        if place in found.new
    )
    # The next file of this bank is read the same way.
    account.layout = {name: value for name, value in asdict(read.layout).items() if value}
    uow.session.flush()
    audit(
        uow,
        clock,
        "statement.imported",
        statement,
        {
            "from": statement.from_on,
            "until": statement.until_on,
            "lines": statement.line_count,
            "added": statement.added,
            "closing": statement.closing,
        },
    )
    matched = match_exact(uow, clock, account)
    start_if_equal(uow, clock, account)
    return Imported(statement, matched)


def remove_statement(
    uow: SocietyUnitOfWork, clock: Clock, statement_id: uuid.UUID, reason: str
) -> BankStatement:
    """For a file of another account. Only the last one, and only while nothing relies on it."""
    uow.authorise(IMPORT)
    account = hold(uow, get_row(uow, BankStatement, statement_id).bank_account_id)
    statement = get_row(uow, BankStatement, statement_id, lock=True)
    every = statements_of(uow, account.id)
    if statement.removed_at or statement.id != max(one.id for one in every):
        raise NotTheLatest
    # A last file without lines in the confirmed time still decides how far the bank is known.
    locked = reconciled_until(uow, account.id)
    if locked and statement.from_on <= locked:
        raise Reconciled
    if statement.id == every[0].id and start_of(uow, account.id):
        raise AlreadyMatched
    mine = (
        StatementLine.society_id == uow.society_id,
        StatementLine.statement_id == statement.id,
    )
    if uow.session.scalar(
        select(MatchLine.id)
        .where(
            MatchLine.society_id == uow.society_id,
            MatchLine.undone_at.is_(None),
            MatchLine.statement_line_id.in_(select(StatementLine.id).where(*mine)),
        )
        .limit(1)
    ):
        raise AlreadyMatched
    now = clock.now()
    uow.session.execute(update(StatementLine).where(*mine).values(removed_at=now))
    statement.removed_at, statement.removed_by = now, uow.context.actor.user_id
    uow.session.flush()
    audit(uow, clock, "statement.removed", statement, {"lines": statement.added}, reason)
    return statement


def list_statements(
    uow: SocietyUnitOfWork, account_id: uuid.UUID, cursor: str | None, limit: int
) -> Page[BankStatement]:
    """The latest first."""
    uow.authorise(READ_BANK)
    get_row(uow, BankAccount, account_id)
    query = select(BankStatement).where(
        BankStatement.society_id == uow.society_id,
        BankStatement.bank_account_id == account_id,
        BankStatement.removed_at.is_(None),
    )
    if cursor:
        query = query.where(BankStatement.id < id_from_cursor(cursor))
    rows = uow.session.scalars(query.order_by(BankStatement.id.desc()).limit(limit + 1)).all()
    shown = rows[:limit]
    return Page(shown, encode_cursor(shown[-1].id) if len(rows) > limit else None)
