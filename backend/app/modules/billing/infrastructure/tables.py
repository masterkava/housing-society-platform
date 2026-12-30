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
    text,
)
from sqlalchemy.dialects.postgresql import DATERANGE, JSONB, ExcludeConstraint, Range
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, DataClass, data_class
from app.core.tables import EditedRow, Instant, SocietyRow

_IN_SCHEMA = {"schema": "billing", "info": data_class(DataClass.SOCIETY)}
_Amount = Numeric(18, 2)


def _to(table: str, column: str, name: str | None = None) -> ForeignKeyConstraint:
    """A reference to a row of the same society."""
    return ForeignKeyConstraint(
        ["society_id", column], [f"{table}.society_id", f"{table}.id"], name=name
    )


class OpeningBalance(EditedRow, Base):
    """What a society brings from its old books. One draft, which is posted once."""

    __tablename__ = "opening_balance"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        UniqueConstraint("society_id"),
        _to("accounting.journal_entry", "entry_id"),
        CheckConstraint("status IN ('draft', 'submitted', 'posted')", name="status"),
        CheckConstraint("(status = 'posted') = (entry_id IS NOT NULL)", name="posted"),
        CheckConstraint(
            "status <> 'posted' OR (decided_by IS DISTINCT FROM submitted_by"
            " AND decided_by IS DISTINCT FROM updated_by)",
            name="second_person",
        ),
        _IN_SCHEMA,
    )

    status: Mapped[str] = mapped_column(Text)
    # Whether the old books kept interest apart. If not, all of it counts as principal.
    interest_known: Mapped[bool] = mapped_column(Boolean)
    # As typed, with amounts as text. Only the journal and the open items count.
    lines: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    dues: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    advances: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    submitted_at: Mapped[datetime | None] = mapped_column(Instant)
    submitted_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    decided_at: Mapped[datetime | None] = mapped_column(Instant)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    decision_reason: Mapped[str | None] = mapped_column(Text)
    entry_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)


class BroughtDue(EditedRow, Base):
    """What a flat owes according to the society's list. No part of the books."""

    __tablename__ = "brought_due"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("society.unit", "unit_id"),
        UniqueConstraint("society_id", "unit_id", name="uq_brought_due_unit"),
        CheckConstraint("principal >= 0 AND interest >= 0 AND advance >= 0", name="amounts"),
        _IN_SCHEMA,
    )

    unit_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    principal: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    interest: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    advance: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    # When the oldest part was due, if the list says it.
    since: Mapped[date | None] = mapped_column(Date)


class ReceivableAccount(SocietyRow, Base):
    """What one member owes for one flat. A new owner gets a new one."""

    __tablename__ = "receivable_account"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("people.party", "party_id"),
        _to("society.unit", "unit_id"),
        CheckConstraint("kind IN ('member', 'occupant', 'customer')", name="kind"),
        CheckConstraint("kind = 'customer' OR unit_id IS NOT NULL", name="unit"),
        Index(
            "uq_receivable_account_member",
            "society_id",
            "unit_id",
            unique=True,
            postgresql_where=text("kind = 'member' AND closed_to_bills_on IS NULL"),
        ),
        _IN_SCHEMA,
    )

    kind: Mapped[str] = mapped_column(Text)
    party_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    unit_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    opened_on: Mapped[date] = mapped_column(Date)
    closed_to_bills_on: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(Instant)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)


class AccountTenure(SocietyRow, Base):
    """Which ownerships an account covers. It goes on while at least one owner stays (ADR-025)."""

    __tablename__ = "account_tenure"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("billing.receivable_account", "account_id"),
        UniqueConstraint("society_id", "tenure_id", name="uq_account_tenure_tenure_id"),
        Index("ix_account_tenure_account_id", "society_id", "account_id"),
        _IN_SCHEMA,
    )

    account_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    # Of the property module, so without a foreign key.
    tenure_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(Instant)


class OpenItem(SocietyRow, Base):
    """Something that is owed. It never changes: payments are allocated to its components."""

    __tablename__ = "open_item"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("billing.receivable_account", "account_id"),
        _to("accounting.journal_entry", "entry_id"),
        CheckConstraint(
            "source_type IN ('opening', 'invoice', 'debit_note', 'transfer')", name="source"
        ),
        CheckConstraint("total > 0", name="total"),
        Index("ix_open_item_account_id", "society_id", "account_id", "due_on"),
        Index("ix_open_item_source_id", "society_id", "source_id"),
        _IN_SCHEMA,
    )

    account_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    source_type: Mapped[str] = mapped_column(Text)
    source_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    # The number of the bill, here or in the old books.
    reference: Mapped[str | None] = mapped_column(Text)
    due_on: Mapped[date] = mapped_column(Date)
    # Stays the same when arrears move to another account, so that their age is kept.
    original_due_on: Mapped[date] = mapped_column(Date)
    interest_known: Mapped[bool] = mapped_column(Boolean)
    # No interest for days before this one. Somebody else has charged them already.
    interest_from: Mapped[date | None] = mapped_column(Date)
    # The date in the ledger. Without one, it is the day on which the account was opened.
    entered_on: Mapped[date | None] = mapped_column(Date)
    component_count: Mapped[int] = mapped_column(Integer)
    total: Mapped[Decimal] = mapped_column(_Amount)
    entry_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(Instant)


class OpenItemComponent(SocietyRow, Base):
    __tablename__ = "open_item_component"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("billing.open_item", "item_id"),
        _to("billing.charge_head", "head_id"),
        _to("accounting.fund", "fund_id"),
        _to("accounting.account", "account_id"),
        CheckConstraint("kind IN ('principal', 'interest', 'tax')", name="kind"),
        CheckConstraint("amount > 0", name="amount"),
        Index("ix_open_item_component_item_id", "society_id", "item_id"),
        _IN_SCHEMA,
    )

    item_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(Text)
    head_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    fund_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    # What was credited for it. Unknown for dues from the old books.
    account_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    bears_interest: Mapped[bool] = mapped_column(Boolean)
    amount: Mapped[Decimal] = mapped_column(_Amount)


class Advance(SocietyRow, Base):
    """Money that a member paid before it was owed."""

    __tablename__ = "advance"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("billing.receivable_account", "account_id"),
        _to("accounting.fund", "fund_id"),
        _to("accounting.journal_entry", "entry_id"),
        _to("billing.credit", "credit_id"),
        UniqueConstraint("society_id", "credit_id", name="uq_advance_credit_id"),
        CheckConstraint("source_type IN ('opening', 'receipt', 'credit_note')", name="source"),
        CheckConstraint("(source_type = 'opening') = (credit_id IS NULL)", name="credit"),
        CheckConstraint("amount > 0", name="amount"),
        Index("ix_advance_account_id", "society_id", "account_id"),
        _IN_SCHEMA,
    )

    account_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    source_type: Mapped[str] = mapped_column(Text)
    source_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    reference: Mapped[str | None] = mapped_column(Text)
    fund_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    amount: Mapped[Decimal] = mapped_column(_Amount)
    entry_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(Instant)
    entered_on: Mapped[date | None] = mapped_column(Date)
    # The credit that it is left over from.
    credit_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)


# Rules


class Policy(SocietyRow, Base):
    """How the society bills. A change is a new row, and bills keep pointing at the old one."""

    __tablename__ = "policy"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        UniqueConstraint("society_id", "number", name="uq_policy_number"),
        CheckConstraint("months IN (1, 2, 3, 6, 12)", name="months"),
        CheckConstraint("due_days BETWEEN 0 AND 120 AND grace_days BETWEEN 0 AND 120", name="days"),
        CheckConstraint("interest_percent BETWEEN 0 AND 100", name="interest"),
        CheckConstraint(
            "settling_order IN ('principal_first', 'interest_first')", name="settling_order"
        ),
        CheckConstraint("gst_method IN ('whole', 'excess')", name="gst_method"),
        CheckConstraint("bounce_charge >= 0", name="bounce_charge"),
        _IN_SCHEMA,
    )

    number: Mapped[int] = mapped_column(Integer)
    starts_on: Mapped[date] = mapped_column(Date)
    # How many months one bill covers.
    months: Mapped[int] = mapped_column(Integer)
    due_days: Mapped[int] = mapped_column(Integer)
    grace_days: Mapped[int] = mapped_column(Integer)
    interest_percent: Mapped[Decimal] = mapped_column(Numeric(9, 6))
    settling_order: Mapped[str] = mapped_column(Text)
    round_to_rupee: Mapped[bool] = mapped_column(Boolean)
    # None: the society is not registered.
    gst_method: Mapped[str | None] = mapped_column(Text)
    bounce_charge: Mapped[Decimal] = mapped_column(_Amount)
    # How to pay, as printed on every bill.
    payment_note: Mapped[str | None] = mapped_column(Text)
    decision: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Instant)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)


class ChargeHead(EditedRow, Base):
    __tablename__ = "charge_head"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        UniqueConstraint("society_id", "name", name="uq_charge_head_name"),
        _to("accounting.fund", "fund_id"),
        _to("accounting.account", "income_account_id"),
        CheckConstraint(
            "purpose IN ('service', 'water', 'parking', 'sinking_fund', 'repair_fund',"
            " 'major_repair', 'non_occupancy', 'other')",
            name="purpose",
        ),
        _IN_SCHEMA,
    )

    name: Mapped[str] = mapped_column(Text)
    purpose: Mapped[str] = mapped_column(Text)
    fund_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    # Not needed for a fund whose contributions go straight to its balance.
    income_account_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    bears_interest: Mapped[bool] = mapped_column(Boolean)
    counts_for_gst: Mapped[bool] = mapped_column(Boolean)
    position: Mapped[int] = mapped_column(Integer)
    active: Mapped[bool] = mapped_column(Boolean)


class ChargePolicy(SocietyRow, Base):
    """What a charge costs from a day on. The latest one that has begun counts."""

    __tablename__ = "charge_policy"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("billing.charge_head", "head_id"),
        CheckConstraint("per IN ('month', 'year', 'bill')", name="per"),
        CheckConstraint("ends_on >= starts_on", name="span"),
        Index("ix_charge_policy_head_id", "society_id", "head_id", "starts_on"),
        _IN_SCHEMA,
    )

    head_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date | None] = mapped_column(Date)
    per: Mapped[str] = mapped_column(Text)
    # See `domain/charges.py`.
    rule: Mapped[dict[str, Any]] = mapped_column(JSONB)
    applies_to: Mapped[dict[str, Any]] = mapped_column(JSONB)
    decision: Mapped[str] = mapped_column(Text)
    # State rules that it departs from, which somebody saw and accepted.
    accepted: Mapped[list[str]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(Instant)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)


class Reading(SocietyRow, Base):
    """A quantity that somebody types for one bill, for example from a meter."""

    __tablename__ = "reading"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("billing.charge_head", "head_id"),
        _to("society.unit", "unit_id"),
        CheckConstraint("quantity >= 0", name="quantity"),
        Index(
            "uq_reading_current",
            "society_id",
            "head_id",
            "starts_on",
            "unit_id",
            unique=True,
            postgresql_where=text("superseded_at IS NULL"),
        ),
        _IN_SCHEMA,
    )

    head_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    unit_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    starts_on: Mapped[date] = mapped_column(Date)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    created_at: Mapped[datetime] = mapped_column(Instant)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    superseded_at: Mapped[datetime | None] = mapped_column(Instant)


# Bills


class _Decided:
    """Handed in by one person and decided by another."""

    submitted_at: Mapped[datetime | None] = mapped_column(Instant)
    submitted_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    decided_at: Mapped[datetime | None] = mapped_column(Instant)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    decision_reason: Mapped[str | None] = mapped_column(Text)


class BillRun(_Decided, EditedRow, Base):
    __tablename__ = "bill_run"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("billing.policy", "policy_id"),
        CheckConstraint("kind IN ('regular', 'supplementary')", name="kind"),
        CheckConstraint("kind = 'regular' OR reason IS NOT NULL", name="reason"),
        CheckConstraint("months BETWEEN 1 AND 12", name="months"),
        CheckConstraint("due_on >= bill_date", name="due_on"),
        CheckConstraint(
            "status IN ('draft', 'submitted', 'issuing', 'issued', 'withdrawn')", name="status"
        ),
        CheckConstraint(
            "status NOT IN ('issuing', 'issued') OR (decided_by IS DISTINCT FROM submitted_by"
            " AND decided_by IS DISTINCT FROM created_by"
            " AND decided_by IS DISTINCT FROM updated_by)",
            name="second_person",
        ),
        Index(
            "uq_bill_run_open",
            "society_id",
            unique=True,
            postgresql_where=text("status IN ('draft', 'submitted', 'issuing')"),
        ),
        _IN_SCHEMA,
    )

    kind: Mapped[str] = mapped_column(Text)
    starts_on: Mapped[date] = mapped_column(Date)
    months: Mapped[int] = mapped_column(Integer)
    bill_date: Mapped[date] = mapped_column(Date)
    due_on: Mapped[date] = mapped_column(Date)
    policy_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    # Empty: every charge that is in use.
    head_ids: Mapped[list[str]] = mapped_column(JSONB)
    left_out: Mapped[list[str]] = mapped_column(JSONB)
    reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    # Every calculation is kept. Only the items of the latest one count.
    attempt: Mapped[int] = mapped_column(Integer)
    # The items before this position are done.
    issued_up_to: Mapped[int] = mapped_column(Integer, default=0)
    # Why issuing stopped, if it did.
    problem: Mapped[str | None] = mapped_column(Text)
    finished_at: Mapped[datetime | None] = mapped_column(Instant)


class BillRunItem(SocietyRow, Base):
    """The draft of one bill."""

    __tablename__ = "bill_run_item"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("billing.bill_run", "run_id"),
        _to("society.unit", "unit_id"),
        _to("billing.receivable_account", "account_id"),
        UniqueConstraint(
            "society_id", "run_id", "attempt", "unit_id", name="uq_bill_run_item_unit"
        ),
        _IN_SCHEMA,
    )

    run_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    attempt: Mapped[int] = mapped_column(Integer)
    position: Mapped[int] = mapped_column(Integer)
    unit_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    # None: nobody owns the flat.
    account_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    lines: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    charges: Mapped[Decimal] = mapped_column(_Amount)
    interest: Mapped[Decimal] = mapped_column(_Amount)
    tax: Mapped[Decimal] = mapped_column(_Amount)
    total: Mapped[Decimal] = mapped_column(_Amount)
    # The charges of the last regular bill, to compare with.
    previous: Mapped[Decimal | None] = mapped_column(_Amount)
    # Why it cannot be issued, and because of which charge.
    problems: Mapped[list[dict[str, str | None]]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(Instant)


class _Numbered:
    """A document with a number. It never changes, and the numbers have no gaps."""

    year_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    serial: Mapped[int] = mapped_column(Integer)
    number: Mapped[str] = mapped_column(Text)
    line_count: Mapped[int] = mapped_column(Integer)
    total: Mapped[Decimal] = mapped_column(_Amount)
    entry_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(Instant)


class Invoice(_Numbered, SocietyRow, Base):
    """A bill, as it was given to the member. On screen it is called a bill."""

    __tablename__ = "invoice"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("accounting.financial_year", "year_id"),
        _to("billing.invoice", "replaces_id"),
        _to("billing.bill_run", "run_id"),
        _to("billing.receivable_account", "account_id"),
        _to("society.unit", "unit_id"),
        _to("billing.policy", "policy_id"),
        _to("accounting.journal_entry", "entry_id"),
        UniqueConstraint("society_id", "number", name="uq_invoice_number"),
        UniqueConstraint("society_id", "year_id", "serial", name="uq_invoice_serial"),
        UniqueConstraint("society_id", "run_id", "unit_id", name="uq_invoice_run_unit"),
        UniqueConstraint("society_id", "replaces_id", name="uq_invoice_replaces_id"),
        CheckConstraint("kind IN ('regular', 'supplementary', 'replacement')", name="kind"),
        CheckConstraint("(kind = 'replacement') = (replaces_id IS NOT NULL)", name="replaces"),
        CheckConstraint("total > 0", name="total"),
        Index("ix_invoice_account_id", "society_id", "account_id", "bill_date"),
        _IN_SCHEMA,
    )

    kind: Mapped[str] = mapped_column(Text)
    replaces_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    account_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    unit_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    # As they were called on that day.
    flat: Mapped[str] = mapped_column(Text)
    billed_to: Mapped[str] = mapped_column(Text)
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date] = mapped_column(Date)
    bill_date: Mapped[date] = mapped_column(Date)
    due_on: Mapped[date] = mapped_column(Date)
    # Owed before this bill, less what was paid in advance.
    brought_forward: Mapped[Decimal] = mapped_column(_Amount)
    payment_note: Mapped[str | None] = mapped_column(Text)
    policy_id: Mapped[uuid.UUID] = mapped_column(Uuid)


_LINE_KINDS = "kind IN ('charge', 'interest', 'tax', 'rounding')"
_LINE_AMOUNT = "amount > 0 OR (kind = 'rounding' AND amount <> 0)"


class InvoiceLine(SocietyRow, Base):
    __tablename__ = "invoice_line"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("billing.invoice", "invoice_id"),
        _to("billing.charge_head", "head_id"),
        _to("billing.charge_policy", "charge_policy_id"),
        _to("billing.open_item_component", "component_id"),
        _to("accounting.fund", "fund_id"),
        _to("accounting.account", "account_id"),
        UniqueConstraint("society_id", "invoice_id", "position", name="uq_invoice_line_position"),
        CheckConstraint(_LINE_KINDS, name="kind"),
        CheckConstraint(_LINE_AMOUNT, name="amount"),
        Index("ix_invoice_line_component_id", "society_id", "component_id"),
        _IN_SCHEMA,
    )

    invoice_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    position: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    head_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    charge_policy_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # The part of the due that this line belongs to. Rounding belongs to one of the charges.
    component_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    fund_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    account_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    amount: Mapped[Decimal] = mapped_column(_Amount)
    # How the amount came about.
    inputs: Mapped[dict[str, Any]] = mapped_column(JSONB)


class BilledPeriod(SocietyRow, Base):
    """Keeps a flat from being billed twice for the same charge and month (invariant 15)."""

    __tablename__ = "billed_period"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("society.unit", "unit_id"),
        _to("billing.charge_head", "head_id"),
        _to("billing.invoice", "invoice_id"),
        ExcludeConstraint(
            ("society_id", "="),
            ("unit_id", "="),
            ("head_id", "="),
            ("period", "&&"),
            using="gist",
            where=text("released_at IS NULL"),
            name="ex_billed_period_period",
        ),
        Index("ix_billed_period_invoice_id", "society_id", "invoice_id"),
        _IN_SCHEMA,
    )

    unit_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    head_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    invoice_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    period: Mapped[Range[date]] = mapped_column(DATERANGE)
    # Set when the bill was cancelled, so that another one can take its place.
    released_at: Mapped[datetime | None] = mapped_column(Instant)


class InterestCharge(SocietyRow, Base):
    """Interest on one component for some days. No day counts twice (invariant 12)."""

    __tablename__ = "interest_charge"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("billing.open_item_component", "component_id", "fk_interest_charge_component"),
        _to("billing.open_item_component", "charged_as", "fk_interest_charge_charged_as"),
        CheckConstraint("NOT isempty(days)", name="days"),
        CheckConstraint("amount >= 0 AND principal > 0", name="amount"),
        ExcludeConstraint(
            ("society_id", "="),
            ("component_id", "="),
            ("days", "&&"),
            using="gist",
            where=text("released_at IS NULL"),
            name="ex_interest_charge_days",
        ),
        Index("ix_interest_charge_charged_as", "society_id", "charged_as"),
        _IN_SCHEMA,
    )

    component_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    days: Mapped[Range[date]] = mapped_column(DATERANGE)
    principal: Mapped[Decimal] = mapped_column(_Amount)
    percent: Mapped[Decimal] = mapped_column(Numeric(9, 6))
    amount: Mapped[Decimal] = mapped_column(_Amount)
    # The interest on a bill that this is a part of.
    charged_as: Mapped[uuid.UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(Instant)
    # Set when it turned out to be wrong. Another row then covers the days that remain.
    released_at: Mapped[datetime | None] = mapped_column(Instant)


# Corrections


class Adjustment(_Decided, EditedRow, Base):
    """A change to what somebody owes, which one person asks for and others agree to."""

    __tablename__ = "adjustment"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("billing.receivable_account", "account_id"),
        _to("accounting.journal_entry", "entry_id"),
        _to("billing.note", "note_id"),
        CheckConstraint(
            "kind IN ('credit_note', 'debit_note', 'write_off', 'transfer')", name="kind"
        ),
        CheckConstraint("total > 0", name="total"),
        CheckConstraint(
            "status IN ('submitted', 'approved', 'posted', 'rejected', 'withdrawn')",
            name="status",
        ),
        CheckConstraint("(status = 'posted') = (entry_id IS NOT NULL)", name="posted"),
        CheckConstraint(
            "status NOT IN ('approved', 'posted') OR decided_by IS DISTINCT FROM created_by",
            name="second_person",
        ),
        CheckConstraint(
            "status <> 'posted' OR kind NOT IN ('write_off', 'transfer')"
            " OR (seconded_by IS NOT NULL AND seconded_by IS DISTINCT FROM decided_by"
            " AND seconded_by IS DISTINCT FROM created_by)",
            name="two_offices",
        ),
        Index("ix_adjustment_status", "society_id", "status", "id"),
        _IN_SCHEMA,
    )

    kind: Mapped[str] = mapped_column(Text)
    account_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    on_date: Mapped[date] = mapped_column(Date)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB)
    total: Mapped[Decimal] = mapped_column(_Amount)
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    # A write-off and a transfer of arrears need another office after the treasurer.
    seconded_at: Mapped[datetime | None] = mapped_column(Instant)
    seconded_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    entry_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    note_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)


class Note(_Numbered, SocietyRow, Base):
    """A credit note or a debit note."""

    __tablename__ = "note"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("accounting.financial_year", "year_id"),
        _to("billing.receivable_account", "account_id"),
        _to("billing.open_item", "item_id"),
        _to("accounting.journal_entry", "entry_id"),
        UniqueConstraint("society_id", "number", name="uq_note_number"),
        UniqueConstraint("society_id", "kind", "year_id", "serial", name="uq_note_serial"),
        CheckConstraint("kind IN ('credit_note', 'debit_note')", name="kind"),
        CheckConstraint(
            "cause IN ('waiver', 'correction', 'cancellation', 'late_information', 'charge',"
            " 'bounce', 'tax')",
            name="cause",
        ),
        CheckConstraint("total > 0", name="total"),
        Index("ix_note_account_id", "society_id", "account_id"),
        _IN_SCHEMA,
    )

    kind: Mapped[str] = mapped_column(Text)
    cause: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    account_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    # What a credit note corrects.
    item_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    note_date: Mapped[date] = mapped_column(Date)


class NoteLine(SocietyRow, Base):
    __tablename__ = "note_line"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("billing.note", "note_id"),
        _to("billing.open_item_component", "component_id"),
        _to("accounting.fund", "fund_id"),
        _to("accounting.account", "account_id"),
        UniqueConstraint("society_id", "note_id", "position", name="uq_note_line_position"),
        CheckConstraint(_LINE_KINDS, name="kind"),
        CheckConstraint(_LINE_AMOUNT, name="amount"),
        Index("ix_note_line_component_id", "society_id", "component_id"),
        _IN_SCHEMA,
    )

    note_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    position: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    # What a credit note reduces, or what a debit note adds.
    component_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    fund_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    account_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    amount: Mapped[Decimal] = mapped_column(_Amount)


class TaxLine(SocietyRow, Base):
    """What a tax return needs of one document. Of a credit note, it is to be taken off."""

    __tablename__ = "tax_line"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        CheckConstraint(
            "document_type IN ('invoice', 'debit_note', 'credit_note')", name="document_type"
        ),
        CheckConstraint("treatment IN ('taxed', 'exempt')", name="treatment"),
        Index("ix_tax_line_document_id", "society_id", "document_id"),
        _IN_SCHEMA,
    )

    document_type: Mapped[str] = mapped_column(Text)
    document_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    service_code: Mapped[str] = mapped_column(Text)
    treatment: Mapped[str] = mapped_column(Text)
    method: Mapped[str] = mapped_column(Text)
    rule_version: Mapped[str] = mapped_column(Text)
    taxable: Mapped[Decimal] = mapped_column(_Amount)
    rate: Mapped[Decimal] = mapped_column(Numeric(9, 6))
    central: Mapped[Decimal] = mapped_column(_Amount)
    state: Mapped[Decimal] = mapped_column(_Amount)
    integrated: Mapped[Decimal] = mapped_column(_Amount)


class TaxMonth(SocietyRow, Base):
    """What one document adds to the monthly limit of a flat. A credit note takes off."""

    __tablename__ = "tax_month"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("society.unit", "unit_id"),
        CheckConstraint("extract(day FROM month) = 1", name="month"),
        Index("ix_tax_month_unit_id", "society_id", "unit_id", "month"),
        _IN_SCHEMA,
    )

    unit_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    month: Mapped[date] = mapped_column(Date)
    document_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    counted: Mapped[Decimal] = mapped_column(_Amount)
    taxed: Mapped[Decimal] = mapped_column(_Amount)


# Settling


class Credit(SocietyRow, Base):
    """Something that reduces what a member owes. A reversal is a second one, below zero."""

    __tablename__ = "credit"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("billing.receivable_account", "account_id"),
        _to("billing.credit", "reverses_id"),
        _to("billing.policy", "policy_id"),
        _to("accounting.journal_entry", "entry_id"),
        UniqueConstraint("society_id", "reverses_id", name="uq_credit_reverses_id"),
        CheckConstraint(
            "source_type IN ('receipt', 'advance', 'credit_note', 'write_off', 'transfer')",
            name="source",
        ),
        CheckConstraint("amount <> 0 AND (amount < 0) = (reverses_id IS NOT NULL)", name="amount"),
        Index("ix_credit_account_id", "society_id", "account_id", "entered_on"),
        Index("ix_credit_source_id", "society_id", "source_id"),
        _IN_SCHEMA,
    )

    account_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    source_type: Mapped[str] = mapped_column(Text)
    # The receipt, note, advance or adjustment.
    source_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    reference: Mapped[str | None] = mapped_column(Text)
    amount: Mapped[Decimal] = mapped_column(_Amount)
    # Interest stops on this day. A reversal has the day of what it takes back, as if that had
    # never been.
    effective_on: Mapped[date] = mapped_column(Date)
    # The date in the ledger, which can be later.
    entered_on: Mapped[date] = mapped_column(Date)
    reverses_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # Whose order it followed.
    policy_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    entry_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(Instant)


class Allocation(SocietyRow, Base):
    """What a credit settles of one component."""

    __tablename__ = "allocation"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("billing.credit", "credit_id"),
        _to("billing.open_item_component", "component_id"),
        UniqueConstraint("society_id", "credit_id", "component_id", name="uq_allocation_component"),
        CheckConstraint("amount <> 0", name="amount"),
        Index("ix_allocation_component_id", "society_id", "component_id"),
        _IN_SCHEMA,
    )

    credit_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    component_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    amount: Mapped[Decimal] = mapped_column(_Amount)


class AdvanceUse(SocietyRow, Base):
    """What became of an advance. Below zero, it is available again."""

    __tablename__ = "advance_use"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("billing.advance", "advance_id"),
        _to("billing.credit", "credit_id"),
        UniqueConstraint("society_id", "credit_id", name="uq_advance_use_credit_id"),
        CheckConstraint("kind IN ('applied', 'taken_back')", name="kind"),
        CheckConstraint("amount <> 0", name="amount"),
        Index("ix_advance_use_advance_id", "society_id", "advance_id"),
        _IN_SCHEMA,
    )

    advance_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(Text)
    amount: Mapped[Decimal] = mapped_column(_Amount)
    credit_id: Mapped[uuid.UUID] = mapped_column(Uuid)
