import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, Index, Text, UniqueConstraint, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, DataClass, data_class
from app.core.tables import Instant


class AuditRecord(Base):
    """Append only: the run-time role may insert and read, and nothing else."""

    __tablename__ = "audit_record"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        CheckConstraint("(actor_kind = 'user') = (actor_user_id IS NOT NULL)", name="actor"),
        CheckConstraint("actor_kind IN ('user', 'system')", name="actor_kind"),
        Index("ix_audit_record_object", "society_id", "object_type", "object_id", "id"),
        {"schema": "audit", "info": data_class(DataClass.SOCIETY)},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    society_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    occurred_at: Mapped[datetime] = mapped_column(Instant)
    actor_kind: Mapped[str] = mapped_column(Text)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    action: Mapped[str] = mapped_column(Text)
    object_type: Mapped[str] = mapped_column(Text)
    object_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    changes: Mapped[dict[str, Any]] = mapped_column(JSONB)
    reason: Mapped[str | None] = mapped_column(Text)
    request_id: Mapped[str] = mapped_column(Text)
    digest: Mapped[str] = mapped_column(Text)


class AccountAuditRecord(Base):
    """Sign-in, session and account events of one person. Append only."""

    __tablename__ = "account_audit_record"
    __table_args__ = (
        CheckConstraint("(actor_kind = 'user') = (actor_user_id IS NOT NULL)", name="actor"),
        CheckConstraint("actor_kind IN ('user', 'system')", name="actor_kind"),
        Index("ix_account_audit_record_user", "user_account_id", "id"),
        {"schema": "audit", "info": data_class(DataClass.USER)},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    user_account_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    occurred_at: Mapped[datetime] = mapped_column(Instant)
    actor_kind: Mapped[str] = mapped_column(Text)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    action: Mapped[str] = mapped_column(Text)
    object_type: Mapped[str] = mapped_column(Text)
    object_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    changes: Mapped[dict[str, Any]] = mapped_column(JSONB)
    reason: Mapped[str | None] = mapped_column(Text)
    request_id: Mapped[str] = mapped_column(Text)
    digest: Mapped[str] = mapped_column(Text)


class PlatformAuditRecord(Base):
    """What our own staff did on the platform. Append only."""

    __tablename__ = "platform_audit_record"
    __table_args__ = ({"schema": "audit", "info": data_class(DataClass.PLATFORM)},)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    occurred_at: Mapped[datetime] = mapped_column(Instant)
    staff_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    action: Mapped[str] = mapped_column(Text)
    object_type: Mapped[str] = mapped_column(Text)
    object_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    changes: Mapped[dict[str, Any]] = mapped_column(JSONB)
    reason: Mapped[str | None] = mapped_column(Text)
    request_id: Mapped[str] = mapped_column(Text)
    digest: Mapped[str] = mapped_column(Text)
