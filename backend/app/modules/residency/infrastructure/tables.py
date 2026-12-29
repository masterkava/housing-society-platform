import uuid
from datetime import date, datetime
from typing import Any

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
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, DataClass, data_class
from app.core.tables import EditedRow, Instant, SocietyRow

_IN_SCHEMA = {"schema": "residency", "info": data_class(DataClass.SOCIETY)}


class Application(EditedRow, Base):
    """A tenant whom an owner wants to let to."""

    __tablename__ = "application"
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
        CheckConstraint("kind IN ('let', 'company')", name="kind"),
        CheckConstraint(
            "status IN ('draft', 'submitted', 'under_verification', 'info_requested', 'approved', "
            "'rejected', 'moved_in', 'lapsed', 'withdrawn')",
            name="status",
        ),
        CheckConstraint("ends_on > starts_on", name="term"),
        CheckConstraint("children_count BETWEEN 0 AND 30", name="children_count"),
        CheckConstraint("jsonb_array_length(people) > 0", name="people"),
        # No verification without the owner's word.
        CheckConstraint(
            "confirmed_at IS NOT NULL OR status IN ('draft', 'submitted', 'withdrawn')",
            name="confirmed",
        ),
        CheckConstraint(
            "(occupancy_id IS NOT NULL) = (status IN ('approved', 'moved_in', 'lapsed'))",
            name="occupancy",
        ),
        Index("ix_application_unit_id", "society_id", "unit_id"),
        Index("ix_application_status", "society_id", "status", "id"),
        _IN_SCHEMA,
    )

    unit_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    # The owners who let the flat. After a sale the new ones do not see it.
    tenure_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date] = mapped_column(Date)
    agreement: Mapped[str | None] = mapped_column(Text)
    children_count: Mapped[int] = mapped_column(Integer)
    # The tenant first, then the other adults, with encrypted contacts. They enter the people
    # register only when the application is approved.
    people: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    confirmed_at: Mapped[datetime | None] = mapped_column(Instant)
    # Set when the office recorded a letter instead of the owner's own confirmation.
    confirmation_document: Mapped[str | None] = mapped_column(Text)
    occupancy_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    moved_in_on: Mapped[date | None] = mapped_column(Date)


class VerificationCheck(SocietyRow, Base):
    __tablename__ = "verification_check"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "application_id"],
            ["residency.application.society_id", "residency.application.id"],
        ),
        UniqueConstraint("society_id", "application_id", "kind", name="uq_verification_check_kind"),
        CheckConstraint("kind IN ('identity', 'agreement', 'police')", name="kind"),
        CheckConstraint("state IN ('pending', 'done', 'waived')", name="state"),
        CheckConstraint("state <> 'waived' OR note IS NOT NULL", name="waived"),
        _IN_SCHEMA,
    )

    application_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(Instant)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)


class ApplicationStep(SocietyRow, Base):
    """Each status it had, and why. Append only."""

    __tablename__ = "application_step"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "application_id"],
            ["residency.application.society_id", "residency.application.id"],
        ),
        Index("ix_application_step_application_id", "society_id", "application_id"),
        _IN_SCHEMA,
    )

    application_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    status: Mapped[str] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    at: Mapped[datetime] = mapped_column(Instant)
    by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
