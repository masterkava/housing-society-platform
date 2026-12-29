import uuid
from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import DATERANGE, ExcludeConstraint, Range
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, DataClass, data_class
from app.core.tables import DatedRow, EditedRow, Instant, SocietyRow

_IN_SCHEMA = {"schema": "property", "info": data_class(DataClass.SOCIETY)}


class OwnershipTenure(DatedRow, Base):
    """A period in which the same people own a flat."""

    __tablename__ = "ownership_tenure"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "unit_id"], ["society.unit.society_id", "society.unit.id"]
        ),
        ForeignKeyConstraint(
            ["society_id", "primary_party_id"], ["people.party.society_id", "people.party.id"]
        ),
        CheckConstraint(
            "basis IN ('first_sale', 'resale', 'gift', 'inheritance', 'nomination', "
            "'court_order', 'other', 'unknown')",
            name="basis",
        ),
        CheckConstraint("NOT isempty(period)", name="period"),
        ExcludeConstraint(
            ("society_id", "="),
            ("unit_id", "="),
            ("period", "&&"),
            using="gist",
            where=text("superseded_at IS NULL"),
            name="ex_ownership_tenure_period",
        ),
        _IN_SCHEMA,
    )

    unit_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    # How they came to own it, see `LegalBasis`.
    basis: Mapped[str] = mapped_column(Text)
    document: Mapped[str | None] = mapped_column(Text)
    # Whether the deed says who owns how much.
    shares_stated: Mapped[bool]
    # Whom the office talks to.
    primary_party_id: Mapped[uuid.UUID] = mapped_column(Uuid)


class OwnershipShare(SocietyRow, Base):
    __tablename__ = "ownership_share"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "tenure_id"],
            ["property.ownership_tenure.society_id", "property.ownership_tenure.id"],
        ),
        ForeignKeyConstraint(
            ["society_id", "party_id"], ["people.party.society_id", "people.party.id"]
        ),
        CheckConstraint("(numerator IS NULL) = (denominator IS NULL)", name="stated"),
        CheckConstraint("numerator > 0 AND numerator <= denominator", name="value"),
        UniqueConstraint("society_id", "tenure_id", "party_id", name="uq_ownership_share_party"),
        Index("ix_ownership_share_party_id", "society_id", "party_id"),
        _IN_SCHEMA,
    )

    tenure_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    party_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    # The order of the names in the deed.
    position: Mapped[int] = mapped_column(Integer)
    # One third is stored as 1 and 3, so that nothing is lost by rounding.
    numerator: Mapped[int | None] = mapped_column(Integer)
    denominator: Mapped[int | None] = mapped_column(Integer)


class MemberRecord(DatedRow, Base):
    """Legal membership of the society. Owning a flat does not bring it by itself."""

    __tablename__ = "member_record"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "unit_id"], ["society.unit.society_id", "society.unit.id"]
        ),
        ForeignKeyConstraint(
            ["society_id", "party_id"], ["people.party.society_id", "people.party.id"]
        ),
        CheckConstraint("class IN ('member', 'joint', 'associate', 'provisional')", name="class"),
        CheckConstraint("holder_order > 0", name="holder_order"),
        CheckConstraint("NOT isempty(period)", name="period"),
        ExcludeConstraint(
            ("society_id", "="),
            ("unit_id", "="),
            ("holder_order", "="),
            ("period", "&&"),
            using="gist",
            where=text("superseded_at IS NULL"),
            name="ex_member_record_period",
        ),
        Index("ix_member_record_sort_key", "society_id", "sort_key", "id"),
        Index("ix_member_record_party_id", "society_id", "party_id"),
        _IN_SCHEMA,
    )

    unit_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    party_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    class_: Mapped[str] = mapped_column("class", Text)
    register_number: Mapped[str] = mapped_column(Text)
    sort_key: Mapped[str] = mapped_column(Text(collation="C"))
    # First, second and third named on the certificate.
    holder_order: Mapped[int] = mapped_column(Integer)
    end_reason: Mapped[str | None] = mapped_column(Text)


class ShareCertificate(DatedRow, Base):
    __tablename__ = "share_certificate"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "unit_id"], ["society.unit.society_id", "society.unit.id"]
        ),
        CheckConstraint("shares > 0", name="shares"),
        CheckConstraint(
            "num_nulls(first_share, last_share) <> 1 AND last_share - first_share + 1 = shares",
            name="numbers",
        ),
        CheckConstraint(
            "ended_as IN ('transferred', 'replaced', 'entered_wrongly')", name="ended_as"
        ),
        CheckConstraint("NOT isempty(period)", name="period"),
        ExcludeConstraint(
            ("society_id", "="),
            ("number", "="),
            ("period", "&&"),
            using="gist",
            where=text("superseded_at IS NULL"),
            name="ex_share_certificate_period",
        ),
        Index("ix_share_certificate_unit_id", "society_id", "unit_id"),
        _IN_SCHEMA,
    )

    unit_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    number: Mapped[str] = mapped_column(Text)
    shares: Mapped[int] = mapped_column(Integer)
    # The distinctive numbers printed on the certificate.
    first_share: Mapped[int | None] = mapped_column(Integer)
    last_share: Mapped[int | None] = mapped_column(Integer)
    ended_as: Mapped[str | None] = mapped_column(Text)
    end_reason: Mapped[str | None] = mapped_column(Text)


class ShareCertificateHolder(SocietyRow, Base):
    __tablename__ = "share_certificate_holder"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "certificate_id"],
            ["property.share_certificate.society_id", "property.share_certificate.id"],
        ),
        ForeignKeyConstraint(
            ["society_id", "party_id"], ["people.party.society_id", "people.party.id"]
        ),
        CheckConstraint("position > 0", name="position"),
        UniqueConstraint(
            "society_id", "certificate_id", "position", name="uq_share_certificate_holder_position"
        ),
        UniqueConstraint(
            "society_id", "certificate_id", "party_id", name="uq_share_certificate_holder_party"
        ),
        _IN_SCHEMA,
    )

    certificate_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    position: Mapped[int] = mapped_column(Integer)
    party_id: Mapped[uuid.UUID] = mapped_column(Uuid)


class Occupancy(DatedRow, Base):
    """A period in which a household or organisation uses a flat. A vacant flat has none."""

    __tablename__ = "occupancy"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "unit_id"], ["society.unit.society_id", "society.unit.id"]
        ),
        ForeignKeyConstraint(
            ["society_id", "primary_party_id"], ["people.party.society_id", "people.party.id"]
        ),
        CheckConstraint("kind IN ('owner', 'let', 'company', 'caretaker')", name="kind"),
        CheckConstraint("household BETWEEN 1 AND 9", name="household"),
        CheckConstraint("children_count BETWEEN 0 AND 30", name="children_count"),
        CheckConstraint("NOT isempty(period)", name="period"),
        ExcludeConstraint(
            ("society_id", "="),
            ("unit_id", "="),
            ("household", "="),
            ("period", "&&"),
            using="gist",
            where=text("superseded_at IS NULL"),
            name="ex_occupancy_period",
        ),
        Index("ix_occupancy_primary_party_id", "society_id", "primary_party_id"),
        _IN_SCHEMA,
    )

    unit_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(Text)
    # More than one only where the society allows it.
    household: Mapped[int] = mapped_column(Integer)
    primary_party_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    # Children are counted for safety and never named.
    children_count: Mapped[int] = mapped_column(Integer)
    end_reason: Mapped[str | None] = mapped_column(Text)


class Occupant(DatedRow, Base):
    __tablename__ = "occupant"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "occupancy_id"],
            ["property.occupancy.society_id", "property.occupancy.id"],
        ),
        ForeignKeyConstraint(
            ["society_id", "party_id"], ["people.party.society_id", "people.party.id"]
        ),
        CheckConstraint(
            "relationship IN ('primary', 'co_owner', 'co_tenant', 'spouse', "
            "'parent', 'adult_child', 'sibling', 'relative', 'employee', 'other')",
            name="relationship",
        ),
        CheckConstraint("NOT isempty(period)", name="period"),
        ExcludeConstraint(
            ("society_id", "="),
            ("occupancy_id", "="),
            ("party_id", "="),
            ("period", "&&"),
            using="gist",
            where=text("superseded_at IS NULL"),
            name="ex_occupant_period",
        ),
        Index("ix_occupant_party_id", "society_id", "party_id"),
        _IN_SCHEMA,
    )

    occupancy_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    party_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    relationship: Mapped[str] = mapped_column(Text)


class Lease(EditedRow, Base):
    __tablename__ = "lease"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "occupancy_id"],
            ["property.occupancy.society_id", "property.occupancy.id"],
        ),
        CheckConstraint(
            "police_check IN ('not_started', 'submitted', 'verified')", name="police_check"
        ),
        CheckConstraint("NOT isempty(term)", name="term"),
        UniqueConstraint("society_id", "occupancy_id", name="uq_lease_occupancy_id"),
        _IN_SCHEMA,
    )

    occupancy_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    term: Mapped[Range[date]] = mapped_column(DATERANGE)
    document: Mapped[str | None] = mapped_column(Text)
    police_check: Mapped[str] = mapped_column(Text)


class UnitDelegation(DatedRow, Base):
    """What an owner allows a tenant, or the head of a household another person in it."""

    __tablename__ = "unit_delegation"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "occupancy_id"],
            ["property.occupancy.society_id", "property.occupancy.id"],
        ),
        ForeignKeyConstraint(
            ["society_id", "party_id"], ["people.party.society_id", "people.party.id"]
        ),
        CheckConstraint("power IN ('manage_household', 'manage_vehicles')", name="power"),
        CheckConstraint("NOT isempty(period)", name="period"),
        ExcludeConstraint(
            ("society_id", "="),
            ("occupancy_id", "="),
            ("party_id", "="),
            ("power", "="),
            ("period", "&&"),
            using="gist",
            where=text("superseded_at IS NULL"),
            name="ex_unit_delegation_period",
        ),
        Index("ix_unit_delegation_party_id", "society_id", "party_id"),
        _IN_SCHEMA,
    )

    occupancy_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    # Who may do it.
    party_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    power: Mapped[str] = mapped_column(Text)


class Vehicle(DatedRow, Base):
    """Belongs to a household, so the next one does not see it."""

    __tablename__ = "vehicle"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "occupancy_id"],
            ["property.occupancy.society_id", "property.occupancy.id"],
        ),
        CheckConstraint("kind IN ('car', 'two_wheeler', 'bicycle', 'other')", name="kind"),
        CheckConstraint("NOT isempty(period)", name="period"),
        ExcludeConstraint(
            ("society_id", "="),
            ("registration_number", "="),
            ("period", "&&"),
            using="gist",
            where=text("superseded_at IS NULL"),
            name="ex_vehicle_period",
        ),
        Index("ix_vehicle_occupancy_id", "society_id", "occupancy_id"),
        _IN_SCHEMA,
    )

    occupancy_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(Text)
    registration_number: Mapped[str] = mapped_column(Text)


class ParkingSlot(EditedRow, Base):
    __tablename__ = "parking_slot"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "node_id"],
            ["society.structure_node.society_id", "society.structure_node.id"],
        ),
        CheckConstraint("kind IN ('covered', 'open', 'stilt', 'basement')", name="kind"),
        Index(
            "uq_parking_slot_label",
            "society_id",
            "sort_key",
            unique=True,
            postgresql_where=text("removed_at IS NULL"),
        ),
        _IN_SCHEMA,
    )

    node_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    label: Mapped[str] = mapped_column(Text)
    sort_key: Mapped[str] = mapped_column(Text(collation="C"))
    kind: Mapped[str] = mapped_column(Text)
    removed_at: Mapped[datetime | None] = mapped_column(Instant)


class ParkingAllotment(DatedRow, Base):
    __tablename__ = "parking_allotment"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "slot_id"],
            ["property.parking_slot.society_id", "property.parking_slot.id"],
        ),
        ForeignKeyConstraint(
            ["society_id", "unit_id"], ["society.unit.society_id", "society.unit.id"]
        ),
        CheckConstraint("NOT isempty(period)", name="period"),
        ExcludeConstraint(
            ("society_id", "="),
            ("slot_id", "="),
            ("period", "&&"),
            using="gist",
            where=text("superseded_at IS NULL"),
            name="ex_parking_allotment_period",
        ),
        Index("ix_parking_allotment_unit_id", "society_id", "unit_id"),
        _IN_SCHEMA,
    )

    slot_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    unit_id: Mapped[uuid.UUID] = mapped_column(Uuid)


class RegisterConfirmation(SocietyRow, Base):
    """The society has checked a part of its register and says that it is right."""

    __tablename__ = "register_confirmation"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        CheckConstraint("part IN ('owners', 'residents', 'members', 'parking')", name="part"),
        Index("ix_register_confirmation_part", "society_id", "part", "id"),
        _IN_SCHEMA,
    )

    part: Mapped[str] = mapped_column(Text)
    # How many there were at that moment.
    records: Mapped[int] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(Text)
    confirmed_at: Mapped[datetime] = mapped_column(Instant)
    confirmed_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
