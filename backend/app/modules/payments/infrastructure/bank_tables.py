"""The bank's side: statements, what in the books they belong to, and what was confirmed."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, DataClass, data_class
from app.core.tables import EditedRow, Instant, SocietyRow

_Amount = Numeric(18, 2)
_IN_SCHEMA = {"schema": "payments", "info": data_class(DataClass.SOCIETY)}


def _to(table: str, column: str) -> ForeignKeyConstraint:
    """A reference to a row of the same society."""
    return ForeignKeyConstraint(["society_id", column], [f"{table}.society_id", f"{table}.id"])


class BankAccount(EditedRow, Base):
    """What the society has at a bank, for one account of the books."""

    __tablename__ = "bank_account"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("accounting.account", "ledger_account_id"),
        UniqueConstraint("society_id", "ledger_account_id", name="uq_bank_account_ledger"),
        CheckConstraint("number_end ~ '^[0-9A-Z]{4}$'", name="number_end"),
        _IN_SCHEMA,
    )

    ledger_account_id: Mapped[UUID] = mapped_column(Uuid)
    bank_name: Mapped[str] = mapped_column(Text)
    # The whole number is not needed, and so not kept.
    number_end: Mapped[str] = mapped_column(Text)
    # Which column of this bank's file is which.
    layout: Mapped[dict[str, str] | None] = mapped_column(JSONB(none_as_null=True))


class BankStatement(SocietyRow, Base):
    """One file. Its lines are kept once, even if a later file has them again."""

    __tablename__ = "bank_statement"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("payments.bank_account", "bank_account_id"),
        CheckConstraint("until_on >= from_on", name="span"),
        CheckConstraint("added > 0 AND added <= line_count", name="added"),
        Index("ix_bank_statement_account", "society_id", "bank_account_id", "id"),
        _IN_SCHEMA,
    )

    bank_account_id: Mapped[UUID] = mapped_column(Uuid)
    file_name: Mapped[str] = mapped_column(Text)
    from_on: Mapped[date] = mapped_column(Date)
    until_on: Mapped[date] = mapped_column(Date)
    opening: Mapped[Decimal] = mapped_column(_Amount)
    closing: Mapped[Decimal] = mapped_column(_Amount)
    line_count: Mapped[int] = mapped_column(Integer)
    # How many of them were new.
    added: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(Instant)
    created_by: Mapped[UUID | None] = mapped_column(Uuid)
    removed_at: Mapped[datetime | None] = mapped_column(Instant)
    removed_by: Mapped[UUID | None] = mapped_column(Uuid)


class StatementLine(SocietyRow, Base):
    __tablename__ = "statement_line"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("payments.bank_account", "bank_account_id"),
        _to("payments.bank_statement", "statement_id"),
        CheckConstraint("amount <> 0", name="amount"),
        Index(
            "uq_statement_line_fingerprint",
            "society_id",
            "bank_account_id",
            "fingerprint",
            unique=True,
            postgresql_where=text("removed_at IS NULL"),
        ),
        Index("ix_statement_line_day", "society_id", "bank_account_id", "booked_on", "id"),
        _IN_SCHEMA,
    )

    bank_account_id: Mapped[UUID] = mapped_column(Uuid)
    # The file that brought it first.
    statement_id: Mapped[UUID] = mapped_column(Uuid)
    booked_on: Mapped[date] = mapped_column(Date)
    # Below zero is money that went out.
    amount: Mapped[Decimal] = mapped_column(_Amount)
    description: Mapped[str] = mapped_column(Text)
    reference: Mapped[str | None] = mapped_column(Text)
    balance: Mapped[Decimal | None] = mapped_column(_Amount)
    fingerprint: Mapped[str] = mapped_column(Text)
    removed_at: Mapped[datetime | None] = mapped_column(Instant)


class CarriedItem(SocietyRow, Base):
    """A cheque or deposit of the old books that had not reached the bank when statements began.
    The balance that was brought contains it already."""

    __tablename__ = "carried_item"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("payments.bank_account", "bank_account_id"),
        CheckConstraint("amount <> 0", name="amount"),
        Index("ix_carried_item_account", "society_id", "bank_account_id"),
        _IN_SCHEMA,
    )

    bank_account_id: Mapped[UUID] = mapped_column(Uuid)
    dated_on: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(_Amount)
    description: Mapped[str] = mapped_column(Text)
    reference: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Instant)
    created_by: Mapped[UUID | None] = mapped_column(Uuid)
    removed_at: Mapped[datetime | None] = mapped_column(Instant)


class Reconciliation(EditedRow, Base):
    """The two balances of one day, and everything that lies between them."""

    __tablename__ = "reconciliation"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("payments.bank_account", "bank_account_id"),
        CheckConstraint(
            "status IN ('submitted', 'completed', 'returned', 'withdrawn', 'reopened')",
            name="status",
        ),
        CheckConstraint(
            "status NOT IN ('completed', 'reopened') OR (completed_at IS NOT NULL"
            " AND completed_by IS DISTINCT FROM created_by)",
            name="second_person",
        ),
        Index(
            "uq_reconciliation_submitted",
            "society_id",
            "bank_account_id",
            unique=True,
            postgresql_where=text("status = 'submitted'"),
        ),
        Index(
            "uq_reconciliation_completed",
            "society_id",
            "bank_account_id",
            "as_of",
            unique=True,
            postgresql_where=text("status = 'completed'"),
        ),
        _IN_SCHEMA,
    )

    bank_account_id: Mapped[UUID] = mapped_column(Uuid)
    as_of: Mapped[date] = mapped_column(Date)
    book_balance: Mapped[Decimal] = mapped_column(_Amount)
    bank_balance: Mapped[Decimal] = mapped_column(_Amount)
    # What was open on that day, as it was confirmed. Amounts are text.
    figures: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # Why something at the bank is not in the books.
    note: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    completed_at: Mapped[datetime | None] = mapped_column(Instant)
    completed_by: Mapped[UUID | None] = mapped_column(Uuid)
    # Why it was sent back or opened again.
    reason: Mapped[str | None] = mapped_column(Text)


class ReconciliationMatch(SocietyRow, Base):
    """Movements that are the same money. Both sides add up to the same amount."""

    __tablename__ = "reconciliation_match"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("payments.bank_account", "bank_account_id"),
        _to("payments.reconciliation", "reconciliation_id"),
        CheckConstraint(
            "how IN ('reference', 'voucher', 'recorded', 'person', 'start')", name="how"
        ),
        CheckConstraint("(how = 'start') = (opening IS NOT NULL)", name="opening"),
        Index(
            "uq_reconciliation_match_start",
            "society_id",
            "bank_account_id",
            unique=True,
            postgresql_where=text("how = 'start' AND undone_at IS NULL"),
        ),
        Index("ix_reconciliation_match_account", "society_id", "bank_account_id"),
        _IN_SCHEMA,
    )

    bank_account_id: Mapped[UUID] = mapped_column(Uuid)
    how: Mapped[str] = mapped_column(Text)
    # Of the start: the bank's opening balance with what was carried from the old books.
    opening: Mapped[Decimal | None] = mapped_column(_Amount)
    # Set when a completed reconciliation relies on it. Then nobody can undo it.
    reconciliation_id: Mapped[UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(Instant)
    created_by: Mapped[UUID | None] = mapped_column(Uuid)
    undone_at: Mapped[datetime | None] = mapped_column(Instant)
    undone_by: Mapped[UUID | None] = mapped_column(Uuid)


def _once(column: str) -> Index:
    return Index(
        f"uq_match_line_{column.removesuffix('_id')}",
        "society_id",
        column,
        unique=True,
        postgresql_where=text("undone_at IS NULL"),
    )


class MatchLine(SocietyRow, Base):
    """One movement of a match: at the bank, in the journal, or carried from the old books."""

    __tablename__ = "match_line"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("payments.reconciliation_match", "match_id"),
        _to("payments.statement_line", "statement_line_id"),
        _to("accounting.journal_line", "journal_line_id"),
        _to("payments.carried_item", "carried_item_id"),
        _to("payments.incoming_payment", "payment_id"),
        CheckConstraint(
            "num_nonnulls(statement_line_id, journal_line_id, carried_item_id) = 1", name="one"
        ),
        CheckConstraint(
            "payment_id IS NULL OR journal_line_id IS NOT NULL", name="payment_in_journal"
        ),
        _once("statement_line_id"),
        _once("journal_line_id"),
        _once("carried_item_id"),
        Index("ix_match_line_match", "society_id", "match_id"),
        Index("ix_match_line_payment", "society_id", "payment_id"),
        _IN_SCHEMA,
    )

    match_id: Mapped[UUID] = mapped_column(Uuid)
    statement_line_id: Mapped[UUID | None] = mapped_column(Uuid)
    journal_line_id: Mapped[UUID | None] = mapped_column(Uuid)
    carried_item_id: Mapped[UUID | None] = mapped_column(Uuid)
    # The payment of a member behind the journal line, if there is one.
    payment_id: Mapped[UUID | None] = mapped_column(Uuid)
    # Copies of what the line itself says. The database compares them.
    amount: Mapped[Decimal] = mapped_column(_Amount)
    dated_on: Mapped[date] = mapped_column(Date)
    undone_at: Mapped[datetime | None] = mapped_column(Instant)


class LineVoucher(SocietyRow, Base):
    """A voucher that was prepared from a line of the statement, such as a charge of the bank."""

    __tablename__ = "line_voucher"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("payments.statement_line", "statement_line_id"),
        _to("accounting.voucher", "voucher_id"),
        UniqueConstraint("society_id", "voucher_id", name="uq_line_voucher_voucher"),
        Index("ix_line_voucher_line", "society_id", "statement_line_id"),
        _IN_SCHEMA,
    )

    statement_line_id: Mapped[UUID] = mapped_column(Uuid)
    voucher_id: Mapped[UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(Instant)
