"""Credential tables. Only the `identity` role reads them. The `app` role sees whether the signed-in
person's own session is still active, and nothing else."""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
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
from app.core.tables import Instant

USER = data_class(DataClass.USER)


class UserAccount(Base):
    """A login. Contacts are encrypted, and found again through a keyed hash."""

    __tablename__ = "user_account"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'disabled', 'closed')", name="status"),
        CheckConstraint("phone_hash IS NOT NULL OR email_hash IS NOT NULL", name="has_contact"),
        CheckConstraint("(phone_hash IS NULL) = (phone_encrypted IS NULL)", name="phone"),
        CheckConstraint("(email_hash IS NULL) = (email_encrypted IS NULL)", name="email"),
        # A closed account frees its contacts. A disabled one does not.
        Index(
            "uq_user_account_phone_hash",
            "phone_hash",
            unique=True,
            postgresql_where=text("status <> 'closed'"),
        ),
        Index(
            "uq_user_account_email_hash",
            "email_hash",
            unique=True,
            postgresql_where=text("status <> 'closed'"),
        ),
        {"schema": "identity", "info": USER},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    phone_hash: Mapped[str | None] = mapped_column(Text)
    phone_encrypted: Mapped[str | None] = mapped_column(Text)
    email_hash: Mapped[str | None] = mapped_column(Text)
    email_encrypted: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Instant)
    updated_at: Mapped[datetime] = mapped_column(Instant)


class Credential(Base):
    """A password hash, an encrypted authenticator secret, or the hash of a recovery code."""

    __tablename__ = "credential"
    __table_args__ = (
        ForeignKeyConstraint(["user_account_id"], ["identity.user_account.id"]),
        CheckConstraint("kind IN ('password', 'totp', 'recovery_code')", name="kind"),
        CheckConstraint("(ended_at IS NULL) = (secret IS NOT NULL)", name="ended"),
        Index(
            "uq_credential_current",
            "user_account_id",
            "kind",
            unique=True,
            postgresql_where=text("ended_at IS NULL AND kind <> 'recovery_code'"),
        ),
        Index("ix_credential_user_account_id", "user_account_id"),
        {"schema": "identity", "info": USER},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    user_account_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(Text)
    # Removed when the credential ends.
    secret: Mapped[str | None] = mapped_column(Text)
    # An authenticator counts only after its first code was entered.
    confirmed_at: Mapped[datetime | None] = mapped_column(Instant)
    # A code of an authenticator is accepted once.
    last_used_step: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(Instant)
    ended_at: Mapped[datetime | None] = mapped_column(Instant)


class UserSession(Base):
    """One signed-in device. All its refresh tokens belong to one family, this row."""

    __tablename__ = "session"
    __table_args__ = (
        ForeignKeyConstraint(["user_account_id"], ["identity.user_account.id"]),
        CheckConstraint("client IN ('mobile', 'web')", name="client"),
        CheckConstraint("(ended_at IS NULL) = (end_reason IS NULL)", name="ended"),
        Index("ix_session_user_account_id", "user_account_id", "id"),
        {"schema": "identity", "info": USER},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    user_account_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    client: Mapped[str] = mapped_column(Text)
    device_label: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Instant)
    second_factor_at: Mapped[datetime | None] = mapped_column(Instant)
    last_used_at: Mapped[datetime] = mapped_column(Instant)
    expires_at: Mapped[datetime] = mapped_column(Instant)
    ended_at: Mapped[datetime | None] = mapped_column(Instant)
    end_reason: Mapped[str | None] = mapped_column(Text)


class RefreshToken(Base):
    """Every token ever issued to a session, so that the use of an old one is noticed."""

    __tablename__ = "refresh_token"
    __table_args__ = (
        ForeignKeyConstraint(["session_id"], ["identity.session.id"]),
        UniqueConstraint("token_hash"),
        Index(
            "uq_refresh_token_current",
            "session_id",
            unique=True,
            postgresql_where=text("used_at IS NULL"),
        ),
        {"schema": "identity", "info": USER},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    user_account_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    session_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    token_hash: Mapped[str] = mapped_column(Text)
    previous_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(Instant)
    used_at: Mapped[datetime | None] = mapped_column(Instant)


class OtpChallenge(Base):
    __tablename__ = "otp_challenge"
    __table_args__ = (
        ForeignKeyConstraint(["user_account_id"], ["identity.user_account.id"]),
        CheckConstraint("purpose IN ('sign_in', 'contact_change')", name="purpose"),
        CheckConstraint(
            "(purpose = 'contact_change') = (user_account_id IS NOT NULL)", name="account"
        ),
        CheckConstraint("contact_kind IN ('phone', 'email')", name="contact_kind"),
        {"schema": "identity", "info": USER},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    # Empty for a sign-in: whether the contact has an account is found out only after the check.
    user_account_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    purpose: Mapped[str] = mapped_column(Text)
    contact_kind: Mapped[str] = mapped_column(Text)
    contact_encrypted: Mapped[str] = mapped_column(Text)
    code_hash: Mapped[str] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(Instant)
    expires_at: Mapped[datetime] = mapped_column(Instant)
    consumed_at: Mapped[datetime | None] = mapped_column(Instant)


class Attempt(Base):
    """Counts tries for the rate limits. Holds hashes only."""

    __tablename__ = "attempt"
    __table_args__ = (
        CheckConstraint("kind IN ('code_request', 'password', 'second_factor')", name="kind"),
        Index("ix_attempt_subject", "kind", "subject_hash", "created_at"),
        Index("ix_attempt_address", "kind", "address_hash", "created_at"),
        Index("ix_attempt_created_at", "kind", "created_at"),
        {"schema": "identity", "info": USER},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    # Empty for a sign-in, where the person is not known yet.
    user_account_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(Text)
    subject_hash: Mapped[str] = mapped_column(Text)
    address_hash: Mapped[str] = mapped_column(Text)
    succeeded: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(Instant)
