import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, Integer, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, DataClass, data_class
from app.core.tables import Instant


class StaffMember(Base):
    """One of our own people. The company identity provider checks who they are."""

    __tablename__ = "staff_member"
    __table_args__ = (
        UniqueConstraint("subject"),
        CheckConstraint("role IN ('super_admin', 'operations')", name="role"),
        {"schema": "platform", "info": data_class(DataClass.PLATFORM)},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    # The identity provider's own id of the person, which never changes, unlike an address.
    subject: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Instant)
    ended_at: Mapped[datetime | None] = mapped_column(Instant)


class SocietyRegistration(Base):
    """What the platform knows about a society: that it exists and whether it may work."""

    __tablename__ = "society_registry"
    __table_args__ = (
        UniqueConstraint("creation_key"),
        CheckConstraint("status IN ('onboarding', 'active', 'suspended', 'closed')", name="status"),
        CheckConstraint(
            "organisation_type IN ('cooperative_housing_society', 'apartment_association',"
            " 'gated_community', 'township')",
            name="organisation_type",
        ),
        CheckConstraint(
            "administrator_contact_kind IN ('phone', 'email')", name="administrator_contact_kind"
        ),
        CheckConstraint(
            "num_nonnulls(administrator_name, administrator_contact_kind,"
            " administrator_contact_hash, administrator_contact_encrypted) IN (0, 4)",
            name="administrator",
        ),
        {"schema": "platform", "info": data_class(DataClass.PLATFORM_ABOUT_SOCIETY)},
    )

    society_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    organisation_type: Mapped[str] = mapped_column(Text)
    state_code: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    # The person the platform invites to set the society up.
    administrator_name: Mapped[str | None] = mapped_column(Text)
    administrator_contact_kind: Mapped[str | None] = mapped_column(Text)
    administrator_contact_hash: Mapped[str | None] = mapped_column(Text)
    administrator_contact_encrypted: Mapped[str | None] = mapped_column(Text)
    # Makes a repeated request to create a society return the first one.
    creation_key: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(Instant)
    updated_at: Mapped[datetime] = mapped_column(Instant)
    activated_at: Mapped[datetime | None] = mapped_column(Instant)
