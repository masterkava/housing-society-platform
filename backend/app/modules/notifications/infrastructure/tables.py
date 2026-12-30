import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, DataClass, data_class
from app.core.tables import Instant, SocietyRow


class AccountDelivery(Base):
    """That a message was sent, never to which number or with which code."""

    __tablename__ = "account_delivery"
    __table_args__ = (
        CheckConstraint("channel IN ('sms', 'email')", name="channel"),
        CheckConstraint("status IN ('pending', 'sent', 'failed')", name="status"),
        CheckConstraint("(status = 'pending') = (finished_at IS NULL)", name="finished"),
        Index("ix_account_delivery_user_account_id", "user_account_id", "id"),
        {"schema": "notifications", "info": data_class(DataClass.USER)},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    # Empty when a code goes to somebody who has no account yet.
    user_account_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    channel: Mapped[str] = mapped_column(Text)
    template: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    provider: Mapped[str | None] = mapped_column(Text)
    provider_message_id: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Instant)
    finished_at: Mapped[datetime | None] = mapped_column(Instant)


_OF_SOCIETY = {"schema": "notifications", "info": data_class(DataClass.SOCIETY)}


class Message(SocietyRow, Base):
    """Something that a society told several people at one moment."""

    __tablename__ = "message"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        Index("ix_message_source_id", "society_id", "source_id"),
        Index("ix_message_created_at", "society_id", "created_at"),
        _OF_SOCIETY,
    )

    template: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text)
    # As it was sent. A later change of the template does not change it.
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    # What it is about, for example a notice. The app opens it.
    source_type: Mapped[str] = mapped_column(Text)
    source_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(Instant)
    withdrawn_at: Mapped[datetime | None] = mapped_column(Instant)


class Delivery(SocietyRow, Base):
    """One message to one person on one channel. The entry in the app is the record, and an alert on
    the phone is a copy."""

    __tablename__ = "delivery"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "message_id"],
            ["notifications.message.society_id", "notifications.message.id"],
        ),
        UniqueConstraint(
            "society_id", "message_id", "user_account_id", "channel", name="uq_delivery_person"
        ),
        CheckConstraint("channel IN ('in_app', 'push')", name="channel"),
        CheckConstraint(
            "status IN ('pending', 'sending', 'sent', 'failed', 'cancelled')", name="status"
        ),
        CheckConstraint("channel <> 'in_app' OR status = 'sent'", name="in_app"),
        CheckConstraint("read_at IS NULL OR channel = 'in_app'", name="read"),
        Index(
            "ix_delivery_inbox",
            "society_id",
            "user_account_id",
            "id",
            postgresql_where=text("channel = 'in_app'"),
        ),
        _OF_SOCIETY,
    )

    message_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    user_account_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    channel: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    provider: Mapped[str | None] = mapped_column(Text)
    provider_message_id: Mapped[str | None] = mapped_column(Text)
    claimed_at: Mapped[datetime | None] = mapped_column(Instant)
    created_at: Mapped[datetime] = mapped_column(Instant)
    finished_at: Mapped[datetime | None] = mapped_column(Instant)
    read_at: Mapped[datetime | None] = mapped_column(Instant)


class Preference(SocietyRow, Base):
    """What somebody decided about alerts on their phone. Without a row, the phone rings."""

    __tablename__ = "preference"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        UniqueConstraint(
            "society_id", "user_account_id", "category", name="uq_preference_category"
        ),
        _OF_SOCIETY,
    )

    user_account_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    category: Mapped[str] = mapped_column(Text)
    push: Mapped[bool]
    updated_at: Mapped[datetime] = mapped_column(Instant)
