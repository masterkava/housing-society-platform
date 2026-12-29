import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, DataClass, data_class
from app.core.tables import EditedRow, Instant, SocietyRow

_IN_SCHEMA = {"schema": "accounting", "info": data_class(DataClass.SOCIETY)}
_Amount = Numeric(18, 2)
_ENTRY_TYPES = (
    "entry_type IN ('ordinary', 'opening', 'audit_adjustment', 'appropriation', 'closing',"
    " 'reversal')"
)


def _to(table: str, *columns: str, name: str | None = None) -> ForeignKeyConstraint:
    """A reference to a row of the same society."""
    schema = "" if "." in table else "accounting."
    keys = ["society_id", "id"]
    return ForeignKeyConstraint(
        ["society_id", *columns], [f"{schema}{table}.{key}" for key in keys], name=name
    )


class FinancialYear(SocietyRow, Base):
    __tablename__ = "financial_year"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        CheckConstraint("status IN ('open', 'closed')", name="status"),
        CheckConstraint("(status = 'closed') = (closed_at IS NOT NULL)", name="closed"),
        CheckConstraint("ends_on > starts_on", name="span"),
        _IN_SCHEMA,
    )

    label: Mapped[str] = mapped_column(Text)
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Instant)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    closed_at: Mapped[datetime | None] = mapped_column(Instant)
    closed_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)


FinancialYear.__table__.append_constraint(  # type: ignore[attr-defined]
    ExcludeConstraint(
        ("society_id", "="),
        (func.daterange(FinancialYear.starts_on, FinancialYear.ends_on, "[]"), "&&"),
        using="gist",
        name="ex_financial_year_span",
    )
)


class Period(SocietyRow, Base):
    """A month, or the adjustment period that shares the last day of the year."""

    __tablename__ = "period"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("financial_year", "year_id"),
        UniqueConstraint("society_id", "year_id", "number", name="uq_period_number"),
        CheckConstraint("number BETWEEN 1 AND 13", name="number"),
        CheckConstraint(
            "(kind = 'month' AND number < 13)"
            " OR (kind = 'adjustment' AND number = 13 AND starts_on = ends_on)",
            name="kind",
        ),
        CheckConstraint("ends_on >= starts_on", name="span"),
        CheckConstraint("status IN ('future', 'open', 'soft_closed', 'closed')", name="status"),
        _IN_SCHEMA,
    )

    year_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    number: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(Text)
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(Text)


Period.__table__.append_constraint(  # type: ignore[attr-defined]
    ExcludeConstraint(
        ("society_id", "="),
        (func.daterange(Period.starts_on, Period.ends_on, "[]"), "&&"),
        using="gist",
        where=text("kind = 'month'"),
        name="ex_period_span",
    )
)


class Account(EditedRow, Base):
    __tablename__ = "account"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("account", "parent_id"),
        UniqueConstraint("society_id", "code", name="uq_account_code"),
        UniqueConstraint("society_id", "system_key", name="uq_account_system_key"),
        CheckConstraint(
            "type IN ('asset', 'liability', 'equity', 'income', 'expense')", name="type"
        ),
        CheckConstraint("control IN ('receivable_account', 'party', 'investment')", name="control"),
        CheckConstraint("money IN ('cash', 'bank')", name="money"),
        CheckConstraint(
            "NOT heading OR (parent_id IS NULL AND control IS NULL AND money IS NULL"
            " AND system_key IS NULL)",
            name="heading",
        ),
        _IN_SCHEMA,
    )

    code: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    type: Mapped[str] = mapped_column(Text)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    heading: Mapped[bool] = mapped_column(Boolean)
    # Which sub-ledger every line on it must name.
    control: Mapped[str | None] = mapped_column(Text)
    money: Mapped[str | None] = mapped_column(Text)
    system_key: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean)


class Fund(EditedRow, Base):
    __tablename__ = "fund"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("account", "balance_account_id"),
        UniqueConstraint("society_id", "balance_account_id", name="uq_fund_balance_account"),
        CheckConstraint("treatment IN ('direct', 'through_statement')", name="treatment"),
        CheckConstraint(
            "NOT general OR (active AND treatment = 'through_statement')", name="general"
        ),
        Index("uq_fund_general", "society_id", unique=True, postgresql_where=text("general")),
        _IN_SCHEMA,
    )

    name: Mapped[str] = mapped_column(Text)
    purpose: Mapped[str] = mapped_column(Text)
    general: Mapped[bool] = mapped_column(Boolean)
    restricted: Mapped[bool] = mapped_column(Boolean)
    treatment: Mapped[str] = mapped_column(Text)
    balance_account_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    active: Mapped[bool] = mapped_column(Boolean)


class Investment(EditedRow, Base):
    """A deposit certificate. How much is in it comes from the ledger, where it is a sub-ledger."""

    __tablename__ = "investment"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("fund", "fund_id"),
        _to("account", "account_id"),
        UniqueConstraint("society_id", "bank", "reference", name="uq_investment_reference"),
        CheckConstraint("principal > 0", name="principal"),
        CheckConstraint("rate >= 0", name="rate"),
        CheckConstraint("matures_on > starts_on", name="span"),
        CheckConstraint("interest IN ('paid_out', 'cumulative')", name="interest"),
        _IN_SCHEMA,
    )

    fund_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    account_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    bank: Mapped[str] = mapped_column(Text)
    reference: Mapped[str] = mapped_column(Text)
    principal: Mapped[Decimal] = mapped_column(_Amount)
    rate: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    starts_on: Mapped[date] = mapped_column(Date)
    matures_on: Mapped[date] = mapped_column(Date)
    interest: Mapped[str] = mapped_column(Text)


class NumberSeries(SocietyRow, Base):
    __tablename__ = "number_series"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("financial_year", "year_id"),
        UniqueConstraint("society_id", "year_id", "kind", name="uq_number_series_kind"),
        _IN_SCHEMA,
    )

    year_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(Text)
    last_number: Mapped[int] = mapped_column(Integer)


class JournalEntry(SocietyRow, Base):
    """Always posted. Triggers refuse any change to it, and any line that is added later."""

    __tablename__ = "journal_entry"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        UniqueConstraint("society_id", "id", "entry_date", name="uq_journal_entry_date"),
        _to("financial_year", "year_id"),
        _to("period", "period_id"),
        _to("journal_entry", "reverses_id"),
        UniqueConstraint("society_id", "year_id", "serial", name="uq_journal_entry_serial"),
        UniqueConstraint("society_id", "number", name="uq_journal_entry_number"),
        UniqueConstraint("society_id", "posting_key", name="uq_journal_entry_posting_key"),
        UniqueConstraint("society_id", "reverses_id", name="uq_journal_entry_reverses"),
        CheckConstraint(_ENTRY_TYPES, name="type"),
        CheckConstraint("(entry_type = 'reversal') = (reverses_id IS NOT NULL)", name="reverses"),
        CheckConstraint(
            "entry_type <> 'appropriation' OR reference IS NOT NULL", name="resolution"
        ),
        CheckConstraint("line_count >= 2", name="line_count"),
        CheckConstraint("total > 0", name="total"),
        CheckConstraint(
            "posted_by IS NULL OR posted_by IS DISTINCT FROM prepared_by", name="second_person"
        ),
        Index(
            "uq_journal_entry_opening",
            "society_id",
            unique=True,
            postgresql_where=text("entry_type = 'opening'"),
        ),
        Index("ix_journal_entry_date", "society_id", "entry_date", "id"),
        Index("ix_journal_entry_period", "society_id", "period_id"),
        _IN_SCHEMA,
    )

    year_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    period_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    serial: Mapped[int] = mapped_column(Integer)
    number: Mapped[str] = mapped_column(Text)
    entry_type: Mapped[str] = mapped_column(Text)
    entry_date: Mapped[date] = mapped_column(Date)
    narration: Mapped[str] = mapped_column(Text)
    reference: Mapped[str | None] = mapped_column(Text)
    # Needed in a soft closed period.
    reason: Mapped[str | None] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(Text)
    source_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    posting_key: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(Text)
    reverses_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    line_count: Mapped[int] = mapped_column(Integer)
    total: Mapped[Decimal] = mapped_column(_Amount)
    prepared_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    posted_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    posted_at: Mapped[datetime] = mapped_column(Instant)


class JournalLine(SocietyRow, Base):
    __tablename__ = "journal_line"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "entry_id", "entry_date"],
            [f"accounting.journal_entry.{key}" for key in ("society_id", "id", "entry_date")],
        ),
        _to("account", "account_id"),
        _to("fund", "fund_id"),
        _to("society.structure_node", "cost_centre_id"),
        UniqueConstraint("society_id", "entry_id", "position", name="uq_journal_line_position"),
        CheckConstraint(
            "(debit > 0 AND credit = 0) OR (credit > 0 AND debit = 0)", name="one_side"
        ),
        CheckConstraint("(sub_ledger_kind IS NULL) = (sub_ledger_id IS NULL)", name="sub_ledger"),
        Index("ix_journal_line_account", "society_id", "account_id", "entry_date", "id"),
        Index(
            "ix_journal_line_sub_ledger",
            "society_id",
            "sub_ledger_kind",
            "sub_ledger_id",
            "entry_date",
            postgresql_where=text("sub_ledger_id IS NOT NULL"),
        ),
        _IN_SCHEMA,
    )

    entry_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    # The same as in the entry, for the index. The foreign key keeps them equal.
    entry_date: Mapped[date] = mapped_column(Date)
    position: Mapped[int] = mapped_column(Integer)
    account_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    fund_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    debit: Mapped[Decimal] = mapped_column(_Amount)
    credit: Mapped[Decimal] = mapped_column(_Amount)
    sub_ledger_kind: Mapped[str | None] = mapped_column(Text)
    sub_ledger_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    cost_centre_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)


class Voucher(EditedRow, Base):
    """What somebody prepares and another person posts. Only then does it reach the journal."""

    __tablename__ = "voucher"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("journal_entry", "reverses_id", name="fk_voucher_reversed"),
        _to("journal_entry", "entry_id", name="fk_voucher_entry"),
        CheckConstraint(
            "entry_type IN ('ordinary', 'audit_adjustment', 'appropriation', 'reversal')",
            name="type",
        ),
        CheckConstraint("(entry_type = 'reversal') = (reverses_id IS NOT NULL)", name="reverses"),
        CheckConstraint("status IN ('draft', 'submitted', 'posted', 'withdrawn')", name="status"),
        CheckConstraint("(status = 'posted') = (entry_id IS NOT NULL)", name="posted"),
        CheckConstraint(
            "status <> 'posted' OR (decided_by IS DISTINCT FROM submitted_by"
            " AND decided_by IS DISTINCT FROM created_by)",
            name="second_person",
        ),
        Index("ix_voucher_status", "society_id", "status", "id"),
        _IN_SCHEMA,
    )

    entry_type: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    entry_date: Mapped[date] = mapped_column(Date)
    narration: Mapped[str] = mapped_column(Text)
    reference: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    # Amounts are text. Reports never read them, only the journal.
    lines: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    reverses_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    submitted_at: Mapped[datetime | None] = mapped_column(Instant)
    submitted_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    decided_at: Mapped[datetime | None] = mapped_column(Instant)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    decision_reason: Mapped[str | None] = mapped_column(Text)
    entry_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)


class CloseRequest(SocietyRow, Base):
    """One person asks to close or reopen, and another agrees."""

    __tablename__ = "close_request"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("financial_year", "year_id"),
        _to("period", "period_id"),
        CheckConstraint("kind IN ('close_period', 'reopen_period', 'close_year')", name="kind"),
        CheckConstraint(
            "status IN ('proposed', 'approved', 'rejected', 'withdrawn')", name="status"
        ),
        CheckConstraint(
            "status <> 'approved' OR decided_by IS DISTINCT FROM created_by", name="second_person"
        ),
        Index(
            "uq_close_request_open",
            "society_id",
            "period_id",
            unique=True,
            postgresql_where=text("status = 'proposed'"),
        ),
        _IN_SCHEMA,
    )

    kind: Mapped[str] = mapped_column(Text)
    year_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    # For a year, its adjustment period.
    period_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    status: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Instant)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    decided_at: Mapped[datetime | None] = mapped_column(Instant)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    decision_reason: Mapped[str | None] = mapped_column(Text)


class PeriodSnapshot(SocietyRow, Base):
    """What a closed period held. The digest covers every entry, so tampering shows."""

    __tablename__ = "period_snapshot"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("period", "period_id"),
        Index(
            "uq_period_snapshot_current",
            "society_id",
            "period_id",
            unique=True,
            postgresql_where=text("superseded_at IS NULL"),
        ),
        _IN_SCHEMA,
    )

    period_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    entry_count: Mapped[int] = mapped_column(Integer)
    digest: Mapped[str] = mapped_column(Text)
    closed_at: Mapped[datetime] = mapped_column(Instant)
    closed_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # Set when the period was reopened.
    superseded_at: Mapped[datetime | None] = mapped_column(Instant)


class PeriodSnapshotBalance(SocietyRow, Base):
    """What moved on one account and fund during the period."""

    __tablename__ = "period_snapshot_balance"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("period_snapshot", "snapshot_id"),
        _to("account", "account_id"),
        _to("fund", "fund_id"),
        UniqueConstraint(
            "society_id",
            "snapshot_id",
            "account_id",
            "fund_id",
            name="uq_period_snapshot_balance_account",
        ),
        _IN_SCHEMA,
    )

    snapshot_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    account_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    fund_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    debit: Mapped[Decimal] = mapped_column(_Amount)
    credit: Mapped[Decimal] = mapped_column(_Amount)
