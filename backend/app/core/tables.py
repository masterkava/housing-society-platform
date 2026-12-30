"""Tables owned by the kernel. Privileges and policies are in the migrations."""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import DATERANGE, JSONB, Range
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, DataClass, data_class

Instant = DateTime(timezone=True)


class OutboxEvent(Base):
    __tablename__ = "outbox_event"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        {"schema": "core", "info": data_class(DataClass.SOCIETY)},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    society_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    type: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    request_id: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Instant)


class PlatformOutboxEvent(Base):
    __tablename__ = "platform_outbox_event"
    __table_args__ = ({"schema": "core", "info": data_class(DataClass.PLATFORM)},)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    type: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    request_id: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Instant)


class OutboxDispatch(Base):
    """What the relay may see: ids, type and queue. Never a payload (ADR-028)."""

    __tablename__ = "outbox_dispatch"
    __table_args__ = (
        CheckConstraint("queue IN ('critical', 'default', 'bulk', 'platform')", name="queue"),
        CheckConstraint("(society_id IS NULL) = (queue = 'platform')", name="platform_queue"),
        Index("ix_outbox_dispatch_society_id", "society_id"),
        Index(
            "ix_outbox_dispatch_due",
            "next_attempt_at",
            postgresql_where=text("acknowledged_at IS NULL AND abandoned_at IS NULL"),
        ),
        {"schema": "core", "info": data_class(DataClass.PLATFORM_ABOUT_SOCIETY)},
    )

    event_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    society_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    event_type: Mapped[str] = mapped_column(Text)
    queue: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Instant)
    next_attempt_at: Mapped[datetime] = mapped_column(Instant)
    attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    published_at: Mapped[datetime | None] = mapped_column(Instant)
    acknowledged_at: Mapped[datetime | None] = mapped_column(Instant)
    abandoned_at: Mapped[datetime | None] = mapped_column(Instant)


class ProcessedEvent(Base):
    __tablename__ = "processed_event"
    __table_args__ = (
        ForeignKeyConstraint(
            ["society_id", "event_id"], ["core.outbox_event.society_id", "core.outbox_event.id"]
        ),
        {"schema": "core", "info": data_class(DataClass.SOCIETY)},
    )

    society_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    event_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    consumer: Mapped[str] = mapped_column(Text, primary_key=True)
    processed_at: Mapped[datetime] = mapped_column(Instant)


class PlatformProcessedEvent(Base):
    __tablename__ = "platform_processed_event"
    __table_args__ = (
        ForeignKeyConstraint(["event_id"], ["core.platform_outbox_event.id"]),
        {"schema": "core", "info": data_class(DataClass.PLATFORM)},
    )

    event_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    consumer: Mapped[str] = mapped_column(Text, primary_key=True)
    processed_at: Mapped[datetime] = mapped_column(Instant)


class IdempotencyKey(Base):
    __tablename__ = "idempotency_key"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        UniqueConstraint("society_id", "actor_user_id", "key"),
        Index("ix_idempotency_key_expires_at", "society_id", "expires_at"),
        {"schema": "core", "info": data_class(DataClass.SOCIETY)},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    society_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    actor_user_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    key: Mapped[str] = mapped_column(Text)
    request_fingerprint: Mapped[str] = mapped_column(Text)
    response: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(Instant)
    expires_at: Mapped[datetime] = mapped_column(Instant)


class Job(Base):
    __tablename__ = "job"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        CheckConstraint("status IN ('queued', 'succeeded', 'failed')", name="status"),
        CheckConstraint("(status = 'queued') = (finished_at IS NULL)", name="finished"),
        {"schema": "core", "info": data_class(DataClass.SOCIETY)},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    society_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    type: Mapped[str] = mapped_column(Text)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    error_code: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(Instant)
    finished_at: Mapped[datetime | None] = mapped_column(Instant)


class SocietyRow:
    """The key of every new society table. The unique key lets others refer to a row together with
    its society."""

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    society_id: Mapped[uuid.UUID] = mapped_column(Uuid)


class EditedRow(SocietyRow):
    """A record that people edit. A change must name the version it is based on."""

    version: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(Instant)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    updated_at: Mapped[datetime] = mapped_column(Instant)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)


class DatedRow(SocietyRow):
    """Something that held for a period. Start included, end excluded, an open side has no date.

    A correction marks the row superseded and adds another, so that the register can be shown as it
    stood on any past day.
    """

    period: Mapped[Range[date]] = mapped_column(DATERANGE)
    created_at: Mapped[datetime] = mapped_column(Instant)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    superseded_at: Mapped[datetime | None] = mapped_column(Instant)
