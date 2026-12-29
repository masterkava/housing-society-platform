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
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, DataClass, data_class
from app.core.tables import EditedRow, Instant, SocietyRow

_IN_SCHEMA = {"schema": "billing", "info": data_class(DataClass.SOCIETY)}
_Amount = Numeric(18, 2)


def _to(table: str, column: str) -> ForeignKeyConstraint:
    """A reference to a row of the same society."""
    return ForeignKeyConstraint(["society_id", column], [f"{table}.society_id", f"{table}.id"])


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


class OpenItem(SocietyRow, Base):
    """Something that is owed. It never changes: payments are allocated to its components."""

    __tablename__ = "open_item"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("billing.receivable_account", "account_id"),
        _to("accounting.journal_entry", "entry_id"),
        CheckConstraint("source_type IN ('opening')", name="source"),
        CheckConstraint("total > 0", name="total"),
        Index("ix_open_item_account_id", "society_id", "account_id", "due_on"),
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
    component_count: Mapped[int] = mapped_column(Integer)
    total: Mapped[Decimal] = mapped_column(_Amount)
    entry_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(Instant)


class OpenItemComponent(SocietyRow, Base):
    __tablename__ = "open_item_component"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("billing.open_item", "item_id"),
        _to("accounting.fund", "fund_id"),
        CheckConstraint("kind IN ('principal', 'interest', 'tax')", name="kind"),
        CheckConstraint("amount > 0", name="amount"),
        Index("ix_open_item_component_item_id", "society_id", "item_id"),
        _IN_SCHEMA,
    )

    item_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(Text)
    fund_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    amount: Mapped[Decimal] = mapped_column(_Amount)


class Advance(SocietyRow, Base):
    """Money that a member paid before it was owed."""

    __tablename__ = "advance"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("billing.receivable_account", "account_id"),
        _to("accounting.fund", "fund_id"),
        _to("accounting.journal_entry", "entry_id"),
        CheckConstraint("source_type IN ('opening')", name="source"),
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
