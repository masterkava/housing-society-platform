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
from app.core.tables import Instant, SocietyRow

_IN_SCHEMA = {"schema": "privacy", "info": data_class(DataClass.SOCIETY)}


class DeletionRule(SocietyRow, Base):
    """That a society lets one kind of old data be deleted. Without an active row nothing is."""

    __tablename__ = "deletion_rule"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        CheckConstraint(
            "kind IN ('visitors', 'incidents', 'applications', 'messages', 'technical')",
            name="kind",
        ),
        CheckConstraint("days BETWEEN 365 AND 3650", name="days"),
        CheckConstraint(
            "status IN ('proposed', 'active', 'refused', 'stopped', 'replaced')", name="status"
        ),
        CheckConstraint(
            "decided_by IS NULL OR decided_by IS DISTINCT FROM proposed_by", name="second_person"
        ),
        CheckConstraint(
            "status IN ('proposed', 'refused', 'stopped') OR decided_by IS NOT NULL",
            name="decided",
        ),
        Index(
            "uq_deletion_rule_open",
            "society_id",
            "kind",
            "status",
            unique=True,
            postgresql_where=text("status IN ('proposed', 'active')"),
        ),
        _IN_SCHEMA,
    )

    kind: Mapped[str] = mapped_column(Text)
    days: Mapped[int] = mapped_column(Integer)
    # Who confirmed the period, and when.
    advice: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    proposed_at: Mapped[datetime] = mapped_column(Instant)
    proposed_by: Mapped[uuid.UUID] = mapped_column(Uuid)
    decided_at: Mapped[datetime | None] = mapped_column(Instant)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    ended_at: Mapped[datetime | None] = mapped_column(Instant)
    ended_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # Why it was refused or stopped.
    end_reason: Mapped[str | None] = mapped_column(Text)
    # The moment of the next round. An event for another moment is a repetition and does nothing.
    next_round_at: Mapped[datetime | None] = mapped_column(Instant)


class DeletionRun(SocietyRow, Base):
    """How much one rule deleted on one day. Written by the role that deletes, together with it."""

    __tablename__ = "deletion_run"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "rule_id"],
            ["privacy.deletion_rule.society_id", "privacy.deletion_rule.id"],
        ),
        UniqueConstraint("society_id", "rule_id", "on_day", name="uq_deletion_run_day"),
        CheckConstraint("removed >= 0", name="removed"),
        _IN_SCHEMA,
    )

    rule_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(Text)
    on_day: Mapped[date] = mapped_column(Date)
    # What was older than this went.
    older_than: Mapped[datetime] = mapped_column(Instant)
    removed: Mapped[int] = mapped_column(Integer)
    finished_at: Mapped[datetime] = mapped_column(Instant)
