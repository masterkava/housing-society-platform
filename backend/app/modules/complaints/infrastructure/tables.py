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
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, DataClass, data_class
from app.core.tables import EditedRow, Instant, SocietyRow

_IN_SCHEMA = {"schema": "complaints", "info": data_class(DataClass.SOCIETY)}
CATEGORIES = (
    "category IN ('plumbing', 'electrical', 'lift', 'water', 'building', 'cleaning', 'security', "
    "'parking', 'neighbours', 'other')"
)


class CategoryRule(EditedRow, Base):
    """What the society decided about one kind of complaint. Without a row the usual times count."""

    __tablename__ = "category_rule"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        UniqueConstraint("society_id", "category", name="uq_category_rule_category"),
        CheckConstraint(CATEGORIES, name="category"),
        CheckConstraint("urgent_hours > 0 AND normal_hours >= urgent_hours", name="hours"),
        _IN_SCHEMA,
    )

    category: Mapped[str] = mapped_column(Text)
    normal_hours: Mapped[int] = mapped_column(Integer)
    urgent_hours: Mapped[int] = mapped_column(Integer)
    # The account of whoever gets every new one.
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)


class Complaint(EditedRow, Base):
    __tablename__ = "complaint"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        UniqueConstraint("society_id", "year", "serial", name="uq_complaint_serial"),
        ForeignKeyConstraint(
            ["society_id", "unit_id"], ["society.unit.society_id", "society.unit.id"]
        ),
        ForeignKeyConstraint(
            ["society_id", "node_id"],
            ["society.structure_node.society_id", "society.structure_node.id"],
        ),
        ForeignKeyConstraint(
            ["society_id", "occupancy_id"],
            ["property.occupancy.society_id", "property.occupancy.id"],
        ),
        ForeignKeyConstraint(
            ["society_id", "tenure_id"],
            ["property.ownership_tenure.society_id", "property.ownership_tenure.id"],
        ),
        CheckConstraint(CATEGORIES, name="category"),
        CheckConstraint("priority IN ('normal', 'urgent')", name="priority"),
        CheckConstraint(
            "place = 'society' OR (place = 'home' AND unit_id IS NOT NULL) "
            "OR (place = 'building' AND node_id IS NOT NULL)",
            name="place",
        ),
        CheckConstraint(
            "status IN ('open', 'assigned', 'in_progress', 'on_hold', 'resolved', 'closed', "
            "'reopened')",
            name="status",
        ),
        CheckConstraint(
            "status NOT IN ('assigned', 'in_progress') OR assignee_id IS NOT NULL", name="assignee"
        ),
        CheckConstraint("status <> 'resolved' OR resolved_at IS NOT NULL", name="resolved"),
        CheckConstraint(
            "(status = 'closed') = (closed_at IS NOT NULL) "
            "AND (status = 'closed') = (outcome IS NOT NULL)",
            name="closed",
        ),
        CheckConstraint("outcome IN ('done', 'declined', 'withdrawn')", name="outcome"),
        CheckConstraint(
            "rating IS NULL OR (rating BETWEEN 1 AND 5 AND outcome = 'done')", name="rating"
        ),
        CheckConstraint("serial > 0", name="serial"),
        Index(
            "ix_complaint_active",
            "society_id",
            "due_at",
            "id",
            postgresql_where=text("status NOT IN ('resolved', 'closed')"),
        ),
        Index("ix_complaint_created_by", "society_id", "created_by", "id"),
        Index("ix_complaint_occupancy_id", "society_id", "occupancy_id"),
        Index("ix_complaint_unit_id", "society_id", "unit_id"),
        Index("ix_complaint_assignee_id", "society_id", "assignee_id"),
        _IN_SCHEMA,
    )

    # The calendar year in India, and the number in it.
    year: Mapped[int] = mapped_column(Integer)
    serial: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(Text)
    details: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(Text)
    place: Mapped[str] = mapped_column(Text)
    # In the person's words, such as "third floor, beside the lift".
    location: Mapped[str | None] = mapped_column(Text)
    # The flat it is about, or whose people reported it.
    unit_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    node_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # The household and the owners whom it belongs to, not whoever comes after them.
    occupancy_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    tenure_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # The office wrote it down for somebody who called or came by.
    by_office: Mapped[bool]
    status: Mapped[str] = mapped_column(Text)
    # The account of the person who answers for it.
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # Who comes, if that is somebody without a login, such as a plumber from outside.
    helper: Mapped[str | None] = mapped_column(Text)
    # When it was raised, or raised again. The time allowed runs from here.
    counted_from: Mapped[datetime] = mapped_column(Instant)
    due_at: Mapped[datetime] = mapped_column(Instant)
    escalated_at: Mapped[datetime | None] = mapped_column(Instant)
    resolved_at: Mapped[datetime | None] = mapped_column(Instant)
    closed_at: Mapped[datetime | None] = mapped_column(Instant)
    outcome: Mapped[str | None] = mapped_column(Text)
    rating: Mapped[int | None] = mapped_column(Integer)


class ComplaintEvent(SocietyRow, Base):
    """The timeline. Append only."""

    __tablename__ = "complaint_event"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "complaint_id"],
            ["complaints.complaint.society_id", "complaints.complaint.id"],
        ),
        CheckConstraint(
            "kind IN ('raised', 'assigned', 'started', 'held', 'resolved', 'confirmed', 'closed', "
            "'lapsed', 'reopened', 'withdrawn', 'escalated', 'changed', 'shared', 'comment')",
            name="kind",
        ),
        CheckConstraint("NOT internal OR kind = 'comment'", name="internal"),
        CheckConstraint("rating BETWEEN 1 AND 5", name="rating"),
        Index("ix_complaint_event_complaint_id", "society_id", "complaint_id", "id"),
        _IN_SCHEMA,
    )

    complaint_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    # Only the office and whoever works on it read this.
    internal: Mapped[bool]
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    helper: Mapped[str | None] = mapped_column(Text)
    until: Mapped[date | None] = mapped_column(Date)
    rating: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(Instant)
    # Empty when nobody did it, but time passed.
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)


class ComplaintPhoto(SocietyRow, Base):
    """Append only."""

    __tablename__ = "complaint_photo"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "event_id"],
            ["complaints.complaint_event.society_id", "complaints.complaint_event.id"],
        ),
        ForeignKeyConstraint(
            ["society_id", "file_id"],
            ["documents.stored_file.society_id", "documents.stored_file.id"],
        ),
        UniqueConstraint("society_id", "file_id", name="uq_complaint_photo_file_id"),
        Index("ix_complaint_photo_event_id", "society_id", "event_id"),
        _IN_SCHEMA,
    )

    event_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    file_id: Mapped[uuid.UUID] = mapped_column(Uuid)
