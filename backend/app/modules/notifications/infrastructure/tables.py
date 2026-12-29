import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, Index, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, DataClass, data_class
from app.core.tables import Instant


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
