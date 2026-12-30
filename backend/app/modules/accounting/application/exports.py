"""The books as files, for the society's accountant and auditor.

Every figure comes from the use case that also shows it on screen, so both agree.
"""

import io
import uuid
import zipfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy import and_, select
from sqlalchemy.orm import aliased

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import FieldError, Invalid
from app.modules.access.public import names_of
from app.modules.accounting.application.common import (
    READ_JOURNAL,
    Books,
    audit,
    sub_ledger_of,
    year_of,
)
from app.modules.accounting.application.reports import (
    Row,
    Section,
    balance_sheet,
    fund_statement,
    income_statement,
    receipts_and_payments,
    trial_balance,
)
from app.modules.accounting.domain.ledger import ZERO, SubLedger
from app.modules.accounting.infrastructure.tables import FinancialYear, JournalEntry, JournalLine
from app.modules.identity.public import require_recent_second_factor
from app.shared.tables import Cell, Table, to_csv

EXPORT = "accounting.journal.export"


@dataclass(frozen=True)
class Span:
    """Both days are included, and lie in one financial year."""

    start: date
    end: date


@dataclass(frozen=True)
class BookFile:
    """One file. Modules above this one add theirs in `composition.py`. `read` checks the
    permission of what it reads."""

    key: str
    read: Callable[[SocietyUnitOfWork, Span], Table]


NameAll = Callable[[Iterable[SubLedger | None]], Mapping[uuid.UUID, str]]


@dataclass(frozen=True)
class Exported:
    name: str
    content_type: str
    content: bytes


def export_books(
    uow: SocietyUnitOfWork,
    clock: Clock,
    span: Span,
    key: str | None,
    others: Sequence[BookFile],
    name_all: NameAll,
) -> Exported:
    """One file, or all of them in an archive. Names of people leave the program here, so it needs
    a fresh second factor and is recorded."""
    uow.authorise(EXPORT)
    require_recent_second_factor(uow, clock)
    year = _one_year(uow, span)
    files = [
        BookFile("journal", lambda uow, span: _journal(uow, span, name_all)),
        *_STATEMENTS,
        *others,
    ]
    wanted = [one for one in files if key in (None, one.key)]
    if not wanted:
        raise Invalid(fields=[FieldError("body.file", "unknown_file", "There is no such file")])
    tables = {one.key: one.read(uow, span) for one in wanted}
    audit(
        uow,
        clock,
        "books.exported",
        "financial_year",
        year.id,
        {"files": key or "all", "start": span.start, "end": span.end},
    )
    days = f"{span.start}-to-{span.end}"
    if key is not None:
        return Exported(f"{key}-{days}.csv", "text/csv", to_csv(tables[key]))
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as target:
        for name, table in tables.items():
            target.writestr(f"{name}.csv", to_csv(table))
    return Exported(f"books-{days}.zip", "application/zip", archive.getvalue())


def _one_year(uow: SocietyUnitOfWork, span: Span) -> FinancialYear:
    year = year_of(uow, span.end)
    if year is None:
        raise Invalid(
            fields=[FieldError("body.end", "no_year", "The books have no year for this day")]
        )
    if span.start > span.end:
        raise Invalid(fields=[FieldError("body.start", "after_end", "Choose an earlier day")])
    if span.start < year.starts_on:
        raise Invalid(fields=[FieldError("body.start", "one_year", "Stay inside one year")])
    return year


def _journal(uow: SocietyUnitOfWork, span: Span, name_all: NameAll) -> Table:
    """Every line of every entry, so that each other statement can be worked out from it."""
    uow.authorise(READ_JOURNAL)
    books, reversed_entry = Books(uow), aliased(JournalEntry)
    found = uow.session.execute(
        select(
            JournalEntry.number,
            JournalEntry.entry_date,
            JournalEntry.entry_type,
            JournalEntry.narration,
            JournalEntry.reference,
            JournalEntry.source_type,
            JournalEntry.reason,
            JournalEntry.prepared_by,
            JournalEntry.posted_by,
            reversed_entry.number.label("reverses"),
            JournalLine.account_id,
            JournalLine.fund_id,
            JournalLine.sub_ledger_kind,
            JournalLine.sub_ledger_id,
            JournalLine.debit,
            JournalLine.credit,
        )
        .join(
            JournalLine,
            and_(
                JournalLine.society_id == JournalEntry.society_id,
                JournalLine.entry_id == JournalEntry.id,
            ),
        )
        .outerjoin(
            reversed_entry,
            and_(
                reversed_entry.society_id == JournalEntry.society_id,
                reversed_entry.id == JournalEntry.reverses_id,
            ),
        )
        .where(
            JournalEntry.society_id == uow.society_id,
            JournalEntry.entry_date.between(span.start, span.end),
        )
        .order_by(JournalEntry.entry_date, JournalEntry.id, JournalLine.position)
    ).all()
    about = name_all({sub_ledger_of(row.sub_ledger_kind, row.sub_ledger_id) for row in found})
    people = names_of(uow, {who for row in found for who in (row.prepared_by, row.posted_by)})
    return Table(
        (
            "Entry", "Date", "Type", "Narration", "Reference", "From", "Reason", "Takes back",
            "Account code", "Account", "Fund", "Concerning", "Debit", "Credit", "Prepared by",
            "Posted by",
        ),
        [
            (
                row.number,
                row.entry_date,
                row.entry_type,
                row.narration,
                row.reference,
                row.source_type,
                row.reason,
                row.reverses,
                books.accounts[row.account_id].code,
                books.accounts[row.account_id].name,
                books.funds[row.fund_id].name,
                about.get(row.sub_ledger_id),
                row.debit,
                row.credit,
                people.get(row.prepared_by),
                people.get(row.posted_by),
            )
            for row in found
        ],
    )  # fmt: skip


def _trial_balance(uow: SocietyUnitOfWork, span: Span) -> Table:
    found = trial_balance(uow, span.end, None)
    rows: list[Sequence[Cell]] = [
        (row.account.code, row.account.name, row.account.type, row.debit, row.credit)
        for row in found.rows
    ]
    if found.earlier_surplus:
        surplus = found.earlier_surplus
        name = "Surplus of earlier years, not yet closed"
        rows.append((None, name, None, max(-surplus, ZERO), max(surplus, ZERO)))
    rows.append((None, "Total", None, found.debit, found.credit))
    return Table(("Account code", "Account", "Type", "Debit", "Credit"), rows)


_COMPARED = ("Part", "Heading", "Account code", "Account", "Amount", "A year earlier")


def _side(name: str, sections: Iterable[Section]) -> list[Sequence[Cell]]:
    return [
        (name, section.name, row.code, row.name, row.amount, row.previous)
        for section in sections
        for row in section.rows
    ]


def _sum(name: str, row: Row) -> Sequence[Cell]:
    return (name, None, None, None, row.amount, row.previous)


def _income(uow: SocietyUnitOfWork, span: Span) -> Table:
    found = income_statement(uow, span.start, span.end, None)
    return Table(
        _COMPARED,
        [
            *_side("Income", found.income),
            _sum("Total income", found.total_income),
            *_side("Expenditure", found.expenses),
            _sum("Total expenditure", found.total_expenses),
            _sum("Surplus, or deficit below zero", found.surplus),
        ],
    )


def _balance_sheet(uow: SocietyUnitOfWork, span: Span) -> Table:
    found = balance_sheet(uow, span.end)
    return Table(
        _COMPARED,
        [
            *_side("Funds", found.funds),
            _sum("Surplus of earlier years, not yet closed", found.surplus_earlier),
            _sum("Surplus of this year", found.surplus_this_year),
            *_side("Liabilities", found.liabilities),
            _sum("Total funds and liabilities", found.total_liabilities_and_funds),
            *_side("Assets", found.assets),
            _sum("Total assets", found.total_assets),
        ],
    )


def _receipts_payments(uow: SocietyUnitOfWork, span: Span) -> Table:
    found = receipts_and_payments(uow, span.start, span.end)

    def side(name: str, sections: Iterable[Section]) -> list[Sequence[Cell]]:
        return [row[:5] for row in _side(name, sections)]

    def money(name: str, closing: bool) -> list[Sequence[Cell]]:
        return [
            (
                name,
                None,
                one.account.code,
                one.account.name,
                one.closing if closing else one.opening,
            )
            for one in found.money
        ]

    return Table(
        _COMPARED[:5],
        [
            *money("Opening balance", closing=False),
            ("Total opening balance", None, None, None, found.opening),
            *side("Receipts", found.receipts),
            ("Total receipts", None, None, None, found.total_receipts),
            *side("Payments", found.payments),
            ("Total payments", None, None, None, found.total_payments),
            *money("Closing balance", closing=True),
            ("Total closing balance", None, None, None, found.closing),
        ],
    )


def _funds(uow: SocietyUnitOfWork, span: Span) -> Table:
    found = fund_statement(uow, span.start, span.end)
    rows = [(row.fund.name, row) for row in found.rows]
    if found.total:
        rows.append(("Total", found.total))
    return Table(
        (
            "Fund", "Opening balance", "Added", "Used", "Closing balance", "In bank and cash",
            "Invested", "Owed by members", "Owed by other funds", "Elsewhere",
        ),
        [
            (
                name, row.opening, row.added, row.used, row.closing, row.in_bank, row.invested,
                row.owed_by_members, row.owed_by_other_funds, row.elsewhere,
            )
            for name, row in rows
        ],
    )  # fmt: skip


_STATEMENTS = (
    BookFile("trial-balance", _trial_balance),
    BookFile("income-expenditure", _income),
    BookFile("balance-sheet", _balance_sheet),
    BookFile("receipts-payments", _receipts_payments),
    BookFile("funds", _funds),
)
