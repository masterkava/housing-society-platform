import uuid
from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKeyConstraint,
    Index,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, DataClass, data_class
from app.core.tables import EditedRow, Instant, SocietyRow

_IN_SCHEMA = {"schema": "announcements", "info": data_class(DataClass.SOCIETY)}


class Notice(EditedRow, Base):
    __tablename__ = "notice"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        CheckConstraint(
            "kind IN ('general', 'service', 'meeting', 'event', 'emergency')", name="kind"
        ),
        CheckConstraint(
            "status IN ('draft', 'submitted', 'scheduled', 'sent', 'failed', 'withdrawn',"
            " 'discarded')",
            name="status",
        ),
        CheckConstraint(
            "status NOT IN ('scheduled', 'sent', 'failed', 'withdrawn')"
            " OR (send_at IS NOT NULL AND published_by IS NOT NULL)",
            name="published",
        ),
        CheckConstraint("status <> 'sent' OR sent_at IS NOT NULL", name="sent"),
        CheckConstraint("(status = 'withdrawn') = (withdraw_reason IS NOT NULL)", name="withdrawn"),
        CheckConstraint("NOT urgent OR kind IN ('service', 'emergency')", name="urgent"),
        CheckConstraint(
            "meeting_kind IN ('annual', 'special', 'redevelopment', 'other')", name="meeting_kind"
        ),
        CheckConstraint(
            "(meeting_kind IS NULL) = (meeting_on IS NULL)"
            " AND (meeting_kind IS NULL OR kind = 'meeting')",
            name="meeting",
        ),
        Index("ix_notice_status", "society_id", "status", "id"),
        _IN_SCHEMA,
    )

    kind: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    # Rings at night too.
    urgent: Mapped[bool]
    # Whom it is meant for: `groups`, `node_ids` and `unit_ids`. The people are looked up when it
    # is sent, and are then in `recipient`.
    audience: Mapped[dict[str, list[str]]] = mapped_column(JSONB)
    # The last day on which it counts as current.
    show_until: Mapped[date] = mapped_column(Date)
    # Of a meeting. Empty for notices from before these were asked for.
    meeting_kind: Mapped[str | None] = mapped_column(Text)
    meeting_on: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(Text)
    submitted_at: Mapped[datetime | None] = mapped_column(Instant)
    submitted_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # Why it came back to whoever wrote it.
    reject_reason: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(Instant)
    published_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    send_at: Mapped[datetime | None] = mapped_column(Instant)
    sent_at: Mapped[datetime | None] = mapped_column(Instant)
    withdrawn_at: Mapped[datetime | None] = mapped_column(Instant)
    withdrawn_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    withdraw_reason: Mapped[str | None] = mapped_column(Text)


class Recipient(SocietyRow, Base):
    """Somebody whom a notice was meant for at the moment it went out. It never changes."""

    __tablename__ = "recipient"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "notice_id"],
            ["announcements.notice.society_id", "announcements.notice.id"],
        ),
        ForeignKeyConstraint(
            ["society_id", "party_id"], ["people.party.society_id", "people.party.id"]
        ),
        # Either a login, or an entry in the register of somebody who has none.
        CheckConstraint("num_nonnulls(user_account_id, party_id) = 1", name="who"),
        UniqueConstraint(
            "society_id", "notice_id", "user_account_id", "party_id",
            name="uq_recipient_who", postgresql_nulls_not_distinct=True,
        ),
        Index(
            "ix_recipient_user_account_id", "society_id", "user_account_id", "notice_id",
            postgresql_where=text("user_account_id IS NOT NULL"),
        ),
        Index("ix_recipient_notice_id", "society_id", "notice_id", "id"),
        _IN_SCHEMA,
    )  # fmt: skip

    notice_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    user_account_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    party_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # The flats for which they got it, as they were called then.
    flats: Mapped[str | None] = mapped_column(Text)
