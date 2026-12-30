import uuid
from datetime import date, datetime

from sqlalchemy import (
    ARRAY,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import DATERANGE, Range
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, DataClass, data_class
from app.core.tables import EditedRow, Instant, SocietyRow

_IN_SCHEMA = {"schema": "people", "info": data_class(DataClass.SOCIETY)}


class Party(EditedRow, Base):
    """A person or organisation that this society knows, with or without a login."""

    __tablename__ = "party"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        UniqueConstraint("society_id", "membership_id", name="uq_party_society_id_membership_id"),
        ForeignKeyConstraint(
            ["society_id", "membership_id"],
            ["access.society_membership.society_id", "access.society_membership.id"],
        ),
        ForeignKeyConstraint(
            ["society_id", "invitation_id"],
            ["access.invitation.society_id", "access.invitation.id"],
        ),
        ForeignKeyConstraint(
            ["society_id", "merged_into"], ["people.party.society_id", "people.party.id"]
        ),
        CheckConstraint("kind IN ('person', 'organisation')", name="kind"),
        CheckConstraint("merged_into IS DISTINCT FROM id", name="merged_into"),
        CheckConstraint("merged_into IS NULL OR membership_id IS NULL", name="merged_login"),
        Index("ix_party_sort_key", "society_id", "sort_key", "id"),
        Index("ix_party_merged_into", "society_id", "merged_into"),
        Index("ix_party_invitation_id", "society_id", "invitation_id"),
        _IN_SCHEMA,
    )

    kind: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str] = mapped_column(Text)
    sort_key: Mapped[str] = mapped_column(Text(collation="C"))
    # Set when the person accepts the invitation that was sent for this record.
    membership_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    invitation_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # The record that took over, when somebody was entered twice. Both ids stay valid.
    merged_into: Mapped[uuid.UUID | None] = mapped_column(Uuid)


class ContactPoint(SocietyRow, Base):
    __tablename__ = "contact_point"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "party_id"], ["people.party.society_id", "people.party.id"]
        ),
        CheckConstraint("kind IN ('phone', 'email')", name="kind"),
        CheckConstraint("visibility IN ('private', 'committee')", name="visibility"),
        Index(
            "uq_contact_point_current",
            "society_id",
            "party_id",
            "value_hash",
            unique=True,
            postgresql_where=text("removed_at IS NULL"),
        ),
        Index("ix_contact_point_value_hash", "society_id", "value_hash"),
        _IN_SCHEMA,
    )

    party_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(Text)
    # Several people may share one number, for example a family.
    value_hash: Mapped[str] = mapped_column(Text)
    value_encrypted: Mapped[str] = mapped_column(Text)
    visibility: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Instant)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    removed_at: Mapped[datetime | None] = mapped_column(Instant)


class Representation(SocietyRow, Base):
    """A dated right of one party to act for another, with stated powers."""

    __tablename__ = "representation"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "representative_id"],
            ["people.party.society_id", "people.party.id"],
            name="fk_representation_representative",
        ),
        ForeignKeyConstraint(
            ["society_id", "represented_id"],
            ["people.party.society_id", "people.party.id"],
            name="fk_representation_represented",
        ),
        CheckConstraint(
            "basis IN ('company_signatory', 'power_of_attorney', 'guardian')", name="basis"
        ),
        CheckConstraint("status IN ('proposed', 'active', 'rejected', 'ended')", name="status"),
        CheckConstraint("representative_id <> represented_id", name="two_parties"),
        CheckConstraint("cardinality(powers) > 0", name="powers"),
        CheckConstraint(
            "decided_by IS NULL OR decided_by IS DISTINCT FROM proposed_by", name="second_person"
        ),
        Index("ix_representation_representative_id", "society_id", "representative_id"),
        Index("ix_representation_represented_id", "society_id", "represented_id"),
        _IN_SCHEMA,
    )

    representative_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    represented_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    basis: Mapped[str] = mapped_column(Text)
    powers: Mapped[list[str]] = mapped_column(ARRAY(Text))
    document: Mapped[str] = mapped_column(Text)
    period: Mapped[Range[date]] = mapped_column(DATERANGE)
    status: Mapped[str] = mapped_column(Text)
    proposed_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    proposed_at: Mapped[datetime] = mapped_column(Instant)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    decided_at: Mapped[datetime | None] = mapped_column(Instant)
    ended_at: Mapped[datetime | None] = mapped_column(Instant)


class IdentityDocumentRef(SocietyRow, Base):
    """That somebody saw a document. The number itself is not kept."""

    __tablename__ = "identity_document_ref"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "party_id"], ["people.party.society_id", "people.party.id"]
        ),
        CheckConstraint("kind IN ('pan', 'passport', 'driving_licence', 'voter_id')", name="kind"),
        CheckConstraint("last_four ~ '^[0-9A-Z]{4}$'", name="last_four"),
        Index("ix_identity_document_ref_party_id", "society_id", "party_id"),
        _IN_SCHEMA,
    )

    party_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(Text)
    last_four: Mapped[str] = mapped_column(Text)
    verified_at: Mapped[datetime] = mapped_column(Instant)
    verified_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)


class ConsentRecord(SocietyRow, Base):
    """What somebody decided about their own data, and which words they saw. Append only."""

    __tablename__ = "consent_record"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "contact_point_id"],
            ["people.contact_point.society_id", "people.contact_point.id"],
        ),
        CheckConstraint("purpose IN ('privacy_notice', 'contact_sharing')", name="purpose"),
        CheckConstraint("decision IN ('seen', 'given', 'withdrawn')", name="decision"),
        CheckConstraint("(purpose = 'privacy_notice') = (decision = 'seen')", name="seen"),
        CheckConstraint(
            "(purpose = 'contact_sharing') = (contact_point_id IS NOT NULL)", name="contact"
        ),
        CheckConstraint("wording_version > 0", name="wording_version"),
        Index("ix_consent_record_user_account_id", "society_id", "user_account_id", "id"),
        _IN_SCHEMA,
    )

    # A guard or a worker has no entry in the register, so this is the login and not the party.
    user_account_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    purpose: Mapped[str] = mapped_column(Text)
    decision: Mapped[str] = mapped_column(Text)
    wording_version: Mapped[int] = mapped_column(Integer)
    contact_point_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    at: Mapped[datetime] = mapped_column(Instant)
