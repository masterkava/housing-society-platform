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
from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, DataClass, data_class
from app.core.tables import DatedRow, EditedRow, Instant

_IN_SCHEMA = {"schema": "committee", "info": data_class(DataClass.SOCIETY)}


class Term(EditedRow, Base):
    """The time of one committee. Its planned end is a reminder and takes no rights away."""

    __tablename__ = "term"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        CheckConstraint(
            "basis IN ('first_committee', 'election', 'authority_order')", name="basis"
        ),
        CheckConstraint("planned_end > starts_on", name="planned_end"),
        UniqueConstraint("society_id", "starts_on", name="uq_term_starts_on"),
        _IN_SCHEMA,
    )

    starts_on: Mapped[date] = mapped_column(Date)
    planned_end: Mapped[date | None] = mapped_column(Date)
    basis: Mapped[str] = mapped_column(Text)
    # The resolution, election result or order.
    document: Mapped[str | None] = mapped_column(Text)


class OfficeHolding(DatedRow, Base):
    """Somebody in an office, from the proposal to the end. `created_by` is who proposed it."""

    __tablename__ = "office_holding"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "term_id"], ["committee.term.society_id", "committee.term.id"]
        ),
        ForeignKeyConstraint(
            ["society_id", "party_id"], ["people.party.society_id", "people.party.id"]
        ),
        CheckConstraint(
            "office IN ('chairman', 'secretary', 'treasurer', 'committee_member')", name="office"
        ),
        CheckConstraint("kind IN ('elected', 'co_opted', 'acting')", name="kind"),
        CheckConstraint("kind <> 'acting' OR NOT upper_inf(period)", name="acting"),
        CheckConstraint(
            "status IN ('proposed', 'approved', 'rejected', 'withdrawn')", name="status"
        ),
        CheckConstraint(
            "decided_by IS NULL OR decided_by IS DISTINCT FROM created_by", name="second_person"
        ),
        CheckConstraint("NOT isempty(period)", name="period"),
        ExcludeConstraint(
            ("society_id", "="),
            ("office", "="),
            ("period", "&&"),
            using="gist",
            where=text(
                "superseded_at IS NULL AND status = 'approved' AND office <> 'committee_member'"
            ),
            name="ex_office_holding_seat",
        ),
        ExcludeConstraint(
            ("society_id", "="),
            ("office", "="),
            ("party_id", "="),
            ("period", "&&"),
            using="gist",
            where=text("superseded_at IS NULL AND status IN ('proposed', 'approved')"),
            name="ex_office_holding_person",
        ),
        Index("ix_office_holding_party_id", "society_id", "party_id"),
        _IN_SCHEMA,
    )

    term_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    party_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    office: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    # Empty for the first offices of a new society, to which nobody could agree.
    decided_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    decided_at: Mapped[datetime | None] = mapped_column(Instant)
    end_reason: Mapped[str | None] = mapped_column(Text)
