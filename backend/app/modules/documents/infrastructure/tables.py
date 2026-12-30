import uuid
from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, DataClass, data_class
from app.core.tables import EditedRow, Instant, SocietyRow

_IN_SCHEMA = {"schema": "documents", "info": data_class(DataClass.SOCIETY)}


class StoredFile(SocietyRow, Base):
    """One uploaded file. What it is for is known by the row that refers to it."""

    __tablename__ = "stored_file"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        CheckConstraint("status IN ('pending', 'ready', 'refused')", name="status"),
        CheckConstraint("size > 0", name="size"),
        CheckConstraint("(status = 'ready') = (checksum IS NOT NULL)", name="checksum"),
        CheckConstraint("(status = 'refused') = (refusal IS NOT NULL)", name="refusal"),
        CheckConstraint("used_for IS NULL OR status = 'ready'", name="used"),
        Index("ix_stored_file_created_by", "society_id", "created_by", "created_at"),
        _IN_SCHEMA,
    )

    file_name: Mapped[str] = mapped_column(Text)
    content_type: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text)
    refusal: Mapped[str | None] = mapped_column(Text)
    # SHA-256 of what was checked. It is also part of the storage key.
    checksum: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Instant)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    checked_at: Mapped[datetime | None] = mapped_column(Instant)
    # The kind of record that holds it, such as "documents.version". A file has one use.
    used_for: Mapped[str | None] = mapped_column(Text)


class Document(EditedRow, Base):
    __tablename__ = "document"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "unit_id"], ["society.unit.society_id", "society.unit.id"]
        ),
        ForeignKeyConstraint(
            ["society_id", "tenure_id"],
            ["property.ownership_tenure.society_id", "property.ownership_tenure.id"],
        ),
        ForeignKeyConstraint(
            ["society_id", "occupancy_id"],
            ["property.occupancy.society_id", "property.occupancy.id"],
        ),
        CheckConstraint(
            "category IN ('bye_laws', 'minutes', 'circular', 'report', 'legal', 'form', "
            "'flat_paper', 'other')",
            name="category",
        ),
        CheckConstraint(
            "audience IN ('everyone', 'owners', 'committee', 'flat_owners', 'flat_home')",
            name="audience",
        ),
        CheckConstraint(
            "(category = 'flat_paper') = (unit_id IS NOT NULL) AND "
            "(audience IN ('flat_owners', 'flat_home')) = (unit_id IS NOT NULL)",
            name="unit",
        ),
        CheckConstraint(
            "(audience <> 'flat_owners' OR tenure_id IS NOT NULL) AND "
            "(audience = 'flat_home') = (occupancy_id IS NOT NULL) AND "
            "(unit_id IS NOT NULL OR tenure_id IS NULL)",
            name="readers",
        ),
        CheckConstraint("latest > 0", name="latest"),
        CheckConstraint("(withdrawn_at IS NULL) = (withdrawn_reason IS NULL)", name="withdrawn"),
        Index("ix_document_unit_id", "society_id", "unit_id"),
        _IN_SCHEMA,
    )

    title: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text)
    audience: Mapped[str] = mapped_column(Text)
    # Of the paper itself, for example the day of the meeting.
    dated_on: Mapped[date | None] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(Text)
    unit_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # The owners and the household whom a paper of a flat is about, not whoever comes after them.
    tenure_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    occupancy_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # The number of the newest version.
    latest: Mapped[int] = mapped_column(Integer)
    withdrawn_at: Mapped[datetime | None] = mapped_column(Instant)
    withdrawn_reason: Mapped[str | None] = mapped_column(Text)


class DocumentVersion(SocietyRow, Base):
    """Append only."""

    __tablename__ = "document_version"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "document_id"],
            ["documents.document.society_id", "documents.document.id"],
        ),
        ForeignKeyConstraint(
            ["society_id", "file_id"],
            ["documents.stored_file.society_id", "documents.stored_file.id"],
        ),
        UniqueConstraint("society_id", "document_id", "number", name="uq_document_version_number"),
        UniqueConstraint("society_id", "file_id", name="uq_document_version_file_id"),
        CheckConstraint("number > 0", name="number"),
        _IN_SCHEMA,
    )

    document_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    number: Mapped[int] = mapped_column(Integer)
    file_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    # What is different from the version before.
    change: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Instant)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
