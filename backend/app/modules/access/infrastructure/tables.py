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
from app.core.tables import Instant


class SocietyMembership(Base):
    """Lets a user account act inside a society. It has no legal meaning."""

    __tablename__ = "society_membership"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        UniqueConstraint("society_id", "user_account_id"),
        CheckConstraint("(ended_at IS NULL) = (end_reason IS NULL)", name="ended"),
        Index("ix_society_membership_user_account_id", "user_account_id"),
        {"schema": "access", "info": data_class(DataClass.BRIDGE)},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    society_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    user_account_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    # As the society wrote it in the invitation. The people register takes over in F2.
    display_name: Mapped[str] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(Instant)
    ended_at: Mapped[datetime | None] = mapped_column(Instant)
    end_reason: Mapped[str | None] = mapped_column(Text)


class Invitation(Base):
    """Waits until somebody who has proven the contact accepts it."""

    __tablename__ = "invitation"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        CheckConstraint("contact_kind IN ('phone', 'email')", name="contact_kind"),
        CheckConstraint(
            "status IN ('pending', 'accepted', 'declined', 'cancelled')", name="status"
        ),
        CheckConstraint("(status = 'pending') = (closed_at IS NULL)", name="closed"),
        Index(
            "uq_invitation_pending",
            "society_id",
            "contact_hash",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        Index("ix_invitation_contact_hash", "contact_hash"),
        {"schema": "access", "info": data_class(DataClass.BRIDGE)},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    society_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    display_name: Mapped[str] = mapped_column(Text)
    contact_kind: Mapped[str] = mapped_column(Text)
    contact_hash: Mapped[str] = mapped_column(Text)
    contact_encrypted: Mapped[str] = mapped_column(Text)
    # Set only for the first administrator, whom the platform invites.
    founding: Mapped[bool]
    status: Mapped[str] = mapped_column(Text)
    invited_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(Instant)
    expires_at: Mapped[datetime] = mapped_column(Instant)
    closed_at: Mapped[datetime | None] = mapped_column(Instant)


class RoleAssignment(Base):
    """Somebody's appointment to a role, from the proposal to its end."""

    __tablename__ = "role_assignment"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "membership_id"],
            ["access.society_membership.society_id", "access.society_membership.id"],
        ),
        ForeignKeyConstraint(
            ["society_id", "node_id"],
            ["society.structure_node.society_id", "society.structure_node.id"],
        ),
        CheckConstraint("status IN ('proposed', 'active', 'rejected', 'ended')", name="status"),
        # The database refuses a decision by the person who made the proposal.
        CheckConstraint(
            "decided_by IS NULL OR decided_by IS DISTINCT FROM proposed_by", name="second_person"
        ),
        CheckConstraint("(status = 'ended') = (ended_at IS NOT NULL)", name="ended"),
        Index(
            "uq_role_assignment_open",
            "society_id",
            "membership_id",
            "role",
            "node_id",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=text("status IN ('proposed', 'active')"),
        ),
        {"schema": "access", "info": data_class(DataClass.SOCIETY)},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    society_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    membership_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    role: Mapped[str] = mapped_column(Text)
    # Set when the work is limited to one building.
    node_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    status: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    # Empty for the first administrator.
    proposed_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    proposed_at: Mapped[datetime] = mapped_column(Instant)
    # Empty when the role needs no second person.
    decided_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    decided_at: Mapped[datetime | None] = mapped_column(Instant)
    valid_until: Mapped[datetime | None] = mapped_column(Instant)
    ended_at: Mapped[datetime | None] = mapped_column(Instant)
