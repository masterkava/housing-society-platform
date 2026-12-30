from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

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

_Amount = Numeric(18, 2)
_IN_SCHEMA = {"schema": "expenses", "info": data_class(DataClass.SOCIETY)}


def _to(table: str, column: str) -> ForeignKeyConstraint:
    """A reference to a row of the same society."""
    return ForeignKeyConstraint(["society_id", column], [f"{table}.society_id", f"{table}.id"])


class Decided:
    """Handed in by one person and agreed to by another, and if needed by a second office."""

    submitted_at: Mapped[datetime | None] = mapped_column(Instant)
    submitted_by: Mapped[UUID | None] = mapped_column(Uuid)
    approved_at: Mapped[datetime | None] = mapped_column(Instant)
    approved_by: Mapped[UUID | None] = mapped_column(Uuid)
    seconded_at: Mapped[datetime | None] = mapped_column(Instant)
    seconded_by: Mapped[UUID | None] = mapped_column(Uuid)
    # Why a second office has to agree.
    second_reasons: Mapped[list[str]] = mapped_column(JSONB)
    # One person did both, which the society allows for small amounts.
    alone: Mapped[bool] = mapped_column(Boolean)
    decision_reason: Mapped[str | None] = mapped_column(Text)


class Booked:
    """In the ledger with a number of its own, and possibly taken back."""

    year_id: Mapped[UUID | None] = mapped_column(Uuid)
    serial: Mapped[int | None] = mapped_column(Integer)
    number: Mapped[str | None] = mapped_column(Text)
    entered_on: Mapped[date | None] = mapped_column(Date)
    entry_id: Mapped[UUID | None] = mapped_column(Uuid)
    cancel_asked_at: Mapped[datetime | None] = mapped_column(Instant)
    cancel_asked_by: Mapped[UUID | None] = mapped_column(Uuid)
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    cancel_on: Mapped[date | None] = mapped_column(Date)
    cancelled_by: Mapped[UUID | None] = mapped_column(Uuid)


# The database holds on to the rule about two people, whatever the program does.
_TWO_PEOPLE = (
    CheckConstraint(
        "approved_by IS NULL OR alone OR approved_by IS DISTINCT FROM submitted_by",
        name="second_person",
    ),
    CheckConstraint(
        "seconded_by IS NULL OR (seconded_by IS DISTINCT FROM submitted_by"
        " AND seconded_by IS DISTINCT FROM approved_by)",
        name="second_office",
    ),
    CheckConstraint(
        "status <> 'cancelled' OR (cancel_reason IS NOT NULL AND cancel_on IS NOT NULL"
        " AND cancelled_by IS DISTINCT FROM cancel_asked_by)",
        name="second_person_cancels",
    ),
)


class ExpensePolicy(EditedRow, Base):
    """What the society decided about approvals. The latest approved one holds."""

    __tablename__ = "expense_policy"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        CheckConstraint("status IN ('proposed', 'approved', 'refused')", name="status"),
        CheckConstraint("over_budget IN ('warn', 'second')", name="over_budget"),
        CheckConstraint("second_above >= 0 AND alone_up_to >= 0", name="limits"),
        CheckConstraint(
            "decided_by IS NULL OR decided_by IS DISTINCT FROM created_by", name="second_person"
        ),
        Index(
            "uq_expense_policy_proposed",
            "society_id",
            unique=True,
            postgresql_where=text("status = 'proposed'"),
        ),
        _IN_SCHEMA,
    )

    # Above this a second office agrees. Empty: never because of the amount.
    second_above: Mapped[Decimal | None] = mapped_column(_Amount)
    # Up to this one person may prepare and approve. Empty: always two people.
    alone_up_to: Mapped[Decimal | None] = mapped_column(_Amount)
    restricted_second: Mapped[bool] = mapped_column(Boolean)
    over_budget: Mapped[str] = mapped_column(Text)
    decision: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(Instant)
    decided_by: Mapped[UUID | None] = mapped_column(Uuid)
    decision_reason: Mapped[str | None] = mapped_column(Text)


class Vendor(EditedRow, Base):
    """Whom the society pays. The name is in the register of people."""

    __tablename__ = "vendor"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("people.party", "party_id"),
        UniqueConstraint("society_id", "party_id", name="uq_vendor_party"),
        CheckConstraint("kind IN ('business', 'claimant')", name="kind"),
        CheckConstraint("payment_days BETWEEN 0 AND 365", name="payment_days"),
        _IN_SCHEMA,
    )

    party_id: Mapped[UUID] = mapped_column(Uuid)
    # A claimant is somebody who gets back what they paid for the society.
    kind: Mapped[str] = mapped_column(Text)
    # An individual or a family, whose rate of tax is lower.
    individual: Mapped[bool] = mapped_column(Boolean)
    gstin: Mapped[str | None] = mapped_column(Text)
    pan_encrypted: Mapped[str | None] = mapped_column(Text)
    # What is usually kept back from their bills.
    tds_rule: Mapped[str | None] = mapped_column(Text)
    payment_days: Mapped[int] = mapped_column(Integer)
    active: Mapped[bool] = mapped_column(Boolean)


class VendorBank(EditedRow, Base):
    """Where a vendor's money goes. The latest approved one holds."""

    __tablename__ = "vendor_bank"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("expenses.vendor", "vendor_id"),
        CheckConstraint("status IN ('proposed', 'approved', 'refused')", name="status"),
        CheckConstraint(
            "status <> 'approved' OR (confirmed_how IS NOT NULL"
            " AND decided_by IS DISTINCT FROM created_by)",
            name="second_person",
        ),
        Index(
            "uq_vendor_bank_proposed",
            "society_id",
            "vendor_id",
            unique=True,
            postgresql_where=text("status = 'proposed'"),
        ),
        _IN_SCHEMA,
    )

    vendor_id: Mapped[UUID] = mapped_column(Uuid)
    holder: Mapped[str] = mapped_column(Text)
    account_encrypted: Mapped[str] = mapped_column(Text)
    ifsc: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    # How somebody asked the vendor, other than by the message that brought the change.
    confirmed_how: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(Instant)
    decided_by: Mapped[UUID | None] = mapped_column(Uuid)


class VendorInvoice(EditedRow, Decided, Booked, Base):
    """A bill or a credit note from a vendor. Once posted it never changes."""

    __tablename__ = "vendor_invoice"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("expenses.vendor", "vendor_id"),
        _to("expenses.vendor_invoice", "against_id"),
        _to("accounting.financial_year", "year_id"),
        _to("documents.stored_file", "file_id"),
        _to("accounting.journal_entry", "entry_id"),
        UniqueConstraint("society_id", "number", name="uq_vendor_invoice_number"),
        UniqueConstraint(
            "society_id", "kind", "year_id", "serial", name="uq_vendor_invoice_serial"
        ),
        Index(
            "uq_vendor_invoice_their_number",
            "society_id",
            "vendor_id",
            "kind",
            "fiscal_year",
            "number_key",
            unique=True,
            postgresql_where=text("status NOT IN ('withdrawn', 'cancelled')"),
        ),
        CheckConstraint("kind IN ('invoice', 'credit_note')", name="kind"),
        CheckConstraint(
            "status IN ('draft', 'submitted', 'seconding', 'posted', 'withdrawn', 'cancelled')",
            name="status",
        ),
        CheckConstraint("total > 0 AND retention >= 0 AND tds_earlier >= 0", name="amounts"),
        CheckConstraint("(kind = 'credit_note') = (against_id IS NOT NULL)", name="against"),
        CheckConstraint(
            "(status IN ('posted', 'cancelled')) = (entry_id IS NOT NULL)", name="entry"
        ),
        CheckConstraint(
            "status <> 'posted' OR second_reasons = '[]' OR seconded_by IS NOT NULL",
            name="seconded",
        ),
        CheckConstraint(
            "status NOT IN ('submitted', 'seconding', 'posted') OR payable + tds + advance_used"
            " + retention = total",
            name="adds_up",
        ),
        *_TWO_PEOPLE,
        Index("ix_vendor_invoice_status", "society_id", "status", "id"),
        Index("ix_vendor_invoice_vendor_id", "society_id", "vendor_id", "id"),
        _IN_SCHEMA,
    )

    kind: Mapped[str] = mapped_column(Text)
    vendor_id: Mapped[UUID] = mapped_column(Uuid)
    their_number: Mapped[str] = mapped_column(Text)
    number_key: Mapped[str] = mapped_column(Text)
    invoice_date: Mapped[date] = mapped_column(Date)
    fiscal_year: Mapped[int] = mapped_column(Integer)
    due_on: Mapped[date] = mapped_column(Date)
    narration: Mapped[str] = mapped_column(Text)
    lines: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    total: Mapped[Decimal] = mapped_column(_Amount)
    reverse_charge: Mapped[bool] = mapped_column(Boolean)
    # The vendor is in another state, so the tax is integrated.
    between_states: Mapped[bool] = mapped_column(Boolean)
    tds_rule: Mapped[str | None] = mapped_column(Text)
    tds_earlier: Mapped[Decimal] = mapped_column(_Amount)
    retention: Mapped[Decimal] = mapped_column(_Amount)
    retention_due_on: Mapped[date | None] = mapped_column(Date)
    # The decision that allows spending from a restricted fund.
    resolution: Mapped[str | None] = mapped_column(Text)
    against_id: Mapped[UUID | None] = mapped_column(Uuid)
    # The bill itself, as a picture or a PDF.
    file_id: Mapped[UUID | None] = mapped_column(Uuid)
    status: Mapped[str] = mapped_column(Text)
    # Worked out when it was handed in, and the same when it was posted.
    taxable: Mapped[Decimal | None] = mapped_column(_Amount)
    gst: Mapped[Decimal | None] = mapped_column(_Amount)
    tds: Mapped[Decimal | None] = mapped_column(_Amount)
    advance_used: Mapped[Decimal | None] = mapped_column(_Amount)
    payable: Mapped[Decimal | None] = mapped_column(_Amount)


class PaymentVoucher(EditedRow, Decided, Booked, Base):
    """Permission to pay a vendor or the tax office, and later the record that it was done."""

    __tablename__ = "payment_voucher"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("expenses.vendor", "vendor_id"),
        _to("accounting.account", "money_account_id"),
        _to("accounting.fund", "fund_id"),
        _to("accounting.financial_year", "year_id"),
        _to("accounting.journal_entry", "entry_id"),
        UniqueConstraint("society_id", "number", name="uq_payment_voucher_number"),
        UniqueConstraint("society_id", "year_id", "serial", name="uq_payment_voucher_serial"),
        CheckConstraint("kind IN ('bills', 'advance', 'tax')", name="kind"),
        CheckConstraint("(kind = 'tax') = (vendor_id IS NULL)", name="vendor"),
        CheckConstraint("(kind = 'advance') = (fund_id IS NOT NULL)", name="fund"),
        CheckConstraint("method IN ('cash', 'cheque', 'bank_transfer')", name="method"),
        CheckConstraint("amount > 0 AND tds >= 0 AND net = amount - tds AND net > 0", name="net"),
        CheckConstraint("tds = 0 OR kind = 'advance'", name="tds"),
        CheckConstraint(
            "status IN ('submitted', 'seconding', 'approved', 'paid', 'refused', 'withdrawn',"
            " 'cancelled')",
            name="status",
        ),
        CheckConstraint(
            "(status IN ('paid', 'cancelled')) = (entry_id IS NOT NULL)"
            " AND (entry_id IS NULL) = (paid_on IS NULL)",
            name="entry",
        ),
        CheckConstraint(
            "status NOT IN ('approved', 'paid') OR second_reasons = '[]'"
            " OR seconded_by IS NOT NULL",
            name="seconded",
        ),
        CheckConstraint("paid_on IS NULL OR method = 'cash' OR reference IS NOT NULL", name="paid"),
        *_TWO_PEOPLE,
        Index("ix_payment_voucher_status", "society_id", "status", "id"),
        Index("ix_payment_voucher_vendor_id", "society_id", "vendor_id", "id"),
        _IN_SCHEMA,
    )

    kind: Mapped[str] = mapped_column(Text)
    vendor_id: Mapped[UUID | None] = mapped_column(Uuid)
    method: Mapped[str] = mapped_column(Text)
    money_account_id: Mapped[UUID] = mapped_column(Uuid)
    # Which items it settles and by how much. For tax, which deductions.
    items: Mapped[list[dict[str, str]]] = mapped_column(JSONB)
    # Of an advance.
    fund_id: Mapped[UUID | None] = mapped_column(Uuid)
    tds_rule: Mapped[str | None] = mapped_column(Text)
    amount: Mapped[Decimal] = mapped_column(_Amount)
    tds: Mapped[Decimal] = mapped_column(_Amount)
    net: Mapped[Decimal] = mapped_column(_Amount)
    purpose: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    paid_on: Mapped[date | None] = mapped_column(Date)
    paid_by: Mapped[UUID | None] = mapped_column(Uuid)
    # The number of the cheque, the bank's reference, or of the tax challan.
    reference: Mapped[str | None] = mapped_column(Text)


class VendorItem(SocietyRow, Base):
    """What one fund owes a vendor, holds back, or has paid in advance. It never changes: how much
    is left comes from the settlements."""

    __tablename__ = "vendor_item"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("expenses.vendor", "vendor_id"),
        _to("accounting.fund", "fund_id"),
        _to("accounting.journal_entry", "entry_id"),
        CheckConstraint("side IN ('payable', 'retention', 'advance')", name="side"),
        CheckConstraint("document_kind IN ('opening', 'invoice', 'payment')", name="document_kind"),
        CheckConstraint("amount > 0", name="amount"),
        Index("ix_vendor_item_vendor_id", "society_id", "vendor_id", "id"),
        Index("ix_vendor_item_document_id", "society_id", "document_id"),
        _IN_SCHEMA,
    )

    vendor_id: Mapped[UUID] = mapped_column(Uuid)
    side: Mapped[str] = mapped_column(Text)
    fund_id: Mapped[UUID] = mapped_column(Uuid)
    amount: Mapped[Decimal] = mapped_column(_Amount)
    # Of an advance: tax was kept back from it already.
    taxed: Mapped[bool] = mapped_column(Boolean)
    due_on: Mapped[date] = mapped_column(Date)
    entered_on: Mapped[date] = mapped_column(Date)
    document_kind: Mapped[str] = mapped_column(Text)
    document_id: Mapped[UUID] = mapped_column(Uuid)
    reference: Mapped[str | None] = mapped_column(Text)
    entry_id: Mapped[UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(Instant)


class VendorSettlement(SocietyRow, Base):
    """A document that used up part of an item. Below zero, it gives that part back."""

    __tablename__ = "vendor_settlement"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("expenses.vendor_item", "item_id"),
        _to("accounting.journal_entry", "entry_id"),
        CheckConstraint("amount <> 0", name="amount"),
        CheckConstraint("document_kind IN ('invoice', 'payment')", name="document_kind"),
        Index("ix_vendor_settlement_item_id", "society_id", "item_id"),
        Index("ix_vendor_settlement_document_id", "society_id", "document_id"),
        _IN_SCHEMA,
    )

    item_id: Mapped[UUID] = mapped_column(Uuid)
    amount: Mapped[Decimal] = mapped_column(_Amount)
    entered_on: Mapped[date] = mapped_column(Date)
    document_kind: Mapped[str] = mapped_column(Text)
    document_id: Mapped[UUID] = mapped_column(Uuid)
    entry_id: Mapped[UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(Instant)


class Withholding(EditedRow, Base):
    """Tax kept back from one bill or advance, until it is paid to the government."""

    __tablename__ = "withholding"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("expenses.vendor", "vendor_id"),
        _to("expenses.payment_voucher", "payment_id"),
        UniqueConstraint("society_id", "document_id", name="uq_withholding_document"),
        CheckConstraint("amount > 0 AND base > 0 AND rate > 0", name="amounts"),
        CheckConstraint("deposited_on IS NULL OR payment_id IS NOT NULL", name="deposited"),
        CheckConstraint("cancelled_on IS NULL OR deposited_on IS NULL", name="cancelled"),
        Index("ix_withholding_withheld_on", "society_id", "withheld_on"),
        _IN_SCHEMA,
    )

    vendor_id: Mapped[UUID] = mapped_column(Uuid)
    document_kind: Mapped[str] = mapped_column(Text)
    document_id: Mapped[UUID] = mapped_column(Uuid)
    rule: Mapped[str] = mapped_column(Text)
    section: Mapped[str] = mapped_column(Text)
    base: Mapped[Decimal] = mapped_column(_Amount)
    rate: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    amount: Mapped[Decimal] = mapped_column(_Amount)
    # Each fund's part.
    funds: Mapped[dict[str, str]] = mapped_column(JSONB)
    withheld_on: Mapped[date] = mapped_column(Date)
    # The voucher that pays it, from the moment that it is prepared.
    payment_id: Mapped[UUID | None] = mapped_column(Uuid)
    deposited_on: Mapped[date | None] = mapped_column(Date)
    cancelled_on: Mapped[date | None] = mapped_column(Date)


class Budget(EditedRow, Base):
    """What the society plans to earn and spend in a year. The latest approved one holds."""

    __tablename__ = "budget"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _to("accounting.financial_year", "year_id"),
        CheckConstraint(
            "status IN ('draft', 'submitted', 'approved', 'replaced', 'withdrawn')", name="status"
        ),
        CheckConstraint(
            "decided_by IS NULL OR decided_by IS DISTINCT FROM submitted_by", name="second_person"
        ),
        Index(
            "uq_budget_approved",
            "society_id",
            "year_id",
            unique=True,
            postgresql_where=text("status = 'approved'"),
        ),
        Index(
            "uq_budget_open",
            "society_id",
            "year_id",
            unique=True,
            postgresql_where=text("status IN ('draft', 'submitted')"),
        ),
        _IN_SCHEMA,
    )

    year_id: Mapped[UUID] = mapped_column(Uuid)
    lines: Mapped[list[dict[str, str]]] = mapped_column(JSONB)
    decision: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    submitted_at: Mapped[datetime | None] = mapped_column(Instant)
    submitted_by: Mapped[UUID | None] = mapped_column(Uuid)
    decided_at: Mapped[datetime | None] = mapped_column(Instant)
    decided_by: Mapped[UUID | None] = mapped_column(Uuid)
    decision_reason: Mapped[str | None] = mapped_column(Text)
