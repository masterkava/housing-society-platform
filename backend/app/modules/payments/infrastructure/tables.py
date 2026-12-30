from datetime import date, datetime
from decimal import Decimal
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


class IncomingPayment(EditedRow, Base):
    """One movement of money: an amount of cash, one cheque, or one credit at the bank."""

    __tablename__ = "incoming_payment"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("accounting.account", "money_account_id"),
        _to("accounting.journal_entry", "entry_id"),
        CheckConstraint("method IN ('cash', 'cheque', 'bank_transfer')", name="method"),
        CheckConstraint("amount > 0", name="amount"),
        CheckConstraint(
            "status IN ('received', 'unidentified', 'in_hand', 'cleared', 'bounced', 'cancelled')",
            name="status",
        ),
        CheckConstraint("method = 'cash' OR reference IS NOT NULL", name="reference"),
        CheckConstraint("(method = 'cheque') = (cheque_date IS NOT NULL)", name="cheque_date"),
        CheckConstraint(
            "(money_account_id IS NULL) = (method = 'cheque' AND cleared_on IS NULL)",
            name="money_account",
        ),
        CheckConstraint("paid_on <= received_on AND entered_on >= paid_on", name="days"),
        CheckConstraint(
            "cleared_on IS NULL OR cleared_by IS NULL OR cleared_by IS DISTINCT FROM created_by",
            name="second_person_clears",
        ),
        CheckConstraint(
            "status <> 'cancelled' OR (cancel_reason IS NOT NULL"
            " AND cancelled_by IS DISTINCT FROM cancel_asked_by)",
            name="second_person_cancels",
        ),
        Index("ix_incoming_payment_status", "society_id", "status", "id"),
        Index("ix_incoming_payment_reference_key", "society_id", "reference_key"),
        _IN_SCHEMA,
    )

    method: Mapped[str] = mapped_column(Text)
    amount: Mapped[Decimal] = mapped_column(_Amount)
    # Who paid, in the words of whoever recorded it.
    payer: Mapped[str | None] = mapped_column(Text)
    # The number of the cheque, or the bank's reference.
    reference: Mapped[str | None] = mapped_column(Text)
    # The same without spaces and case, to find it again.
    reference_key: Mapped[str | None] = mapped_column(Text)
    bank_name: Mapped[str | None] = mapped_column(Text)
    cheque_date: Mapped[date | None] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(Text)
    # Where the money is. Of a cheque, once it has cleared.
    money_account_id: Mapped[UUID | None] = mapped_column(Uuid)
    # What part of it is whose, by fund.
    funds: Mapped[dict[str, str]] = mapped_column(JSONB)
    paid_on: Mapped[date] = mapped_column(Date)
    received_on: Mapped[date] = mapped_column(Date)
    # The date in the ledger. Later than the others if their month was closed.
    entered_on: Mapped[date] = mapped_column(Date)
    entry_id: Mapped[UUID] = mapped_column(Uuid)
    status: Mapped[str] = mapped_column(Text)
    cleared_on: Mapped[date | None] = mapped_column(Date)
    cleared_by: Mapped[UUID | None] = mapped_column(Uuid)
    bounced_on: Mapped[date | None] = mapped_column(Date)
    bounce_reason: Mapped[str | None] = mapped_column(Text)
    # Somebody asks for it, and another person agrees.
    cancel_asked_at: Mapped[datetime | None] = mapped_column(Instant)
    cancel_asked_by: Mapped[UUID | None] = mapped_column(Uuid)
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    cancelled_on: Mapped[date | None] = mapped_column(Date)
    cancelled_by: Mapped[UUID | None] = mapped_column(Uuid)


class Receipt(SocietyRow, Base):
    """What a member gets for the part of a payment that is theirs. It never changes. Whether it
    still counts depends on the payment."""

    __tablename__ = "receipt"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("payments.incoming_payment", "payment_id"),
        _to("billing.receivable_account", "account_id"),
        _to("accounting.financial_year", "year_id"),
        _to("accounting.journal_entry", "entry_id"),
        UniqueConstraint("society_id", "number", name="uq_receipt_number"),
        UniqueConstraint("society_id", "year_id", "serial", name="uq_receipt_serial"),
        UniqueConstraint("society_id", "payment_id", "account_id", name="uq_receipt_account"),
        CheckConstraint("amount > 0", name="amount"),
        Index("ix_receipt_account_id", "society_id", "account_id", "id"),
        _IN_SCHEMA,
    )

    payment_id: Mapped[UUID] = mapped_column(Uuid)
    account_id: Mapped[UUID] = mapped_column(Uuid)
    year_id: Mapped[UUID] = mapped_column(Uuid)
    serial: Mapped[int] = mapped_column(Integer)
    number: Mapped[str] = mapped_column(Text)
    receipt_date: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(_Amount)
    # What was not needed for dues, and is kept as an advance.
    advance: Mapped[Decimal] = mapped_column(_Amount)
    # As they were called on that day.
    flat: Mapped[str | None] = mapped_column(Text)
    member: Mapped[str] = mapped_column(Text)
    entry_id: Mapped[UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(Instant)
