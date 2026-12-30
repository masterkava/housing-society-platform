import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKeyConstraint,
    Index,
    Numeric,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, DataClass, data_class
from app.core.tables import EditedRow, Instant


class MaintenanceContract(EditedRow, Base):
    """One term of a contract. A renewal is a row of its own that names the one before it."""

    __tablename__ = "maintenance_contract"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "vendor_id"], ["expenses.vendor.society_id", "expenses.vendor.id"]
        ),
        ForeignKeyConstraint(
            ["society_id", "file_id"],
            ["documents.stored_file.society_id", "documents.stored_file.id"],
        ),
        ForeignKeyConstraint(
            ["society_id", "renews_id"],
            ["assets.maintenance_contract.society_id", "assets.maintenance_contract.id"],
        ),
        CheckConstraint(
            "kind IN ('lift', 'water_tank', 'pest_control', 'fire_safety', 'generator', 'pumps',"
            " 'cctv', 'other')",
            name="kind",
        ),
        CheckConstraint("num_nonnulls(vendor_id, company) = 1", name="company"),
        CheckConstraint("ends_on >= starts_on", name="term"),
        CheckConstraint("amount >= 0", name="amount"),
        CheckConstraint("renews_id <> id", name="renews"),
        CheckConstraint("(closed_at IS NULL) = (close_reason IS NULL)", name="closed"),
        # A renewal that was entered by mistake is closed, and another one can take its place.
        Index(
            "uq_maintenance_contract_renews",
            "society_id",
            "renews_id",
            unique=True,
            postgresql_where=text("closed_at IS NULL"),
        ),
        Index("ix_maintenance_contract_ends_on", "society_id", "ends_on", "id"),
        {"schema": "assets", "info": data_class(DataClass.SOCIETY)},
    )

    kind: Mapped[str] = mapped_column(Text)
    # What exactly is looked after, such as "Both lifts of Tower A".
    covers: Mapped[str] = mapped_column(Text)
    # A vendor of the society, or the name of a company that is not one yet.
    vendor_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    company: Mapped[str | None] = mapped_column(Text)
    starts_on: Mapped[date] = mapped_column(Date)
    # The last day that is covered.
    ends_on: Mapped[date] = mapped_column(Date)
    # For the whole term. It is a note, and never reaches the books.
    amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    note: Mapped[str | None] = mapped_column(Text)
    file_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    renews_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # The last day about which people were reminded. Another last day is another reminder.
    reminded_for: Mapped[date | None] = mapped_column(Date)
    closed_at: Mapped[datetime | None] = mapped_column(Instant)
    closed_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    close_reason: Mapped[str | None] = mapped_column(Text)
