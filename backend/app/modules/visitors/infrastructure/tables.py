import uuid
from datetime import datetime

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
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, DataClass, data_class
from app.core.tables import EditedRow, Instant

_IN_SCHEMA = {"schema": "visitors", "info": data_class(DataClass.SOCIETY)}


def _unit() -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["society_id", "unit_id"], ["society.unit.society_id", "society.unit.id"]
    )


def _occupancy() -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["society_id", "occupancy_id"], ["property.occupancy.society_id", "property.occupancy.id"]
    )


def _gate() -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["society_id", "gate_id"], ["visitors.gate.society_id", "visitors.gate.id"]
    )


class Gate(EditedRow, Base):
    __tablename__ = "gate"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        Index(
            "uq_gate_name",
            "society_id",
            "sort_key",
            unique=True,
            postgresql_where=text("closed_at IS NULL"),
        ),
        _IN_SCHEMA,
    )

    name: Mapped[str] = mapped_column(Text)
    sort_key: Mapped[str] = mapped_column(Text(collation="C"))
    closed_at: Mapped[datetime | None] = mapped_column(Instant)


class GateRule(EditedRow, Base):
    """What the society wants when a flat does not answer. Without a row, the defaults hold."""

    __tablename__ = "gate_rule"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        UniqueConstraint("society_id"),
        CheckConstraint("no_answer IN ('call', 'supervisor', 'refuse')", name="no_answer"),
        CheckConstraint("answer_minutes BETWEEN 1 AND 15", name="answer_minutes"),
        _IN_SCHEMA,
    )

    no_answer: Mapped[str] = mapped_column(Text)
    answer_minutes: Mapped[int] = mapped_column(Integer)


class DeliveryPreference(EditedRow, Base):
    """What a household decided for all deliveries. Without a row, it is asked each time."""

    __tablename__ = "delivery_preference"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _occupancy(),
        UniqueConstraint("society_id", "occupancy_id", name="uq_delivery_preference_occupancy_id"),
        CheckConstraint("choice IN ('ask', 'let_in', 'leave_at_gate')", name="choice"),
        _IN_SCHEMA,
    )

    occupancy_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    choice: Mapped[str] = mapped_column(Text)


class Pass(EditedRow, Base):
    """A household expects somebody. It ends with the household, even if its time is not over."""

    __tablename__ = "pass"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _unit(),
        _occupancy(),
        CheckConstraint("kind IN ('guest', 'delivery', 'cab', 'service')", name="kind"),
        CheckConstraint("status IN ('issued', 'used', 'cancelled')", name="status"),
        CheckConstraint("people_count BETWEEN 1 AND 50", name="people_count"),
        CheckConstraint("admitted BETWEEN 0 AND people_count", name="admitted"),
        CheckConstraint(
            "valid_until > valid_from AND valid_until - valid_from <= interval '24 hours'",
            name="time",
        ),
        CheckConstraint("code ~ '^[0-9]{6}$'", name="code"),
        Index("ix_pass_occupancy_id", "society_id", "occupancy_id", "id"),
        Index(
            "ix_pass_expected",
            "society_id",
            "valid_until",
            postgresql_where=text("status = 'issued'"),
        ),
        _IN_SCHEMA,
    )

    unit_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    occupancy_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(Text)
    visitor_name: Mapped[str] = mapped_column(Text)
    vehicle_number: Mapped[str | None] = mapped_column(Text)
    # How many may come in on it, and how many have. A party does not arrive all at once.
    people_count: Mapped[int] = mapped_column(Integer)
    admitted: Mapped[int] = mapped_column(Integer)
    valid_from: Mapped[datetime] = mapped_column(Instant)
    valid_until: Mapped[datetime] = mapped_column(Instant)
    # What the visitor tells the guard. The household sees it again to share it, so it is not
    # hashed. It is worth nothing away from this gate and after this day.
    code: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)


class GateEntry(EditedRow, Base):
    """Somebody at the gate, from the question to the household until they leave. `created_by` is
    the guard."""

    __tablename__ = "gate_entry"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _gate(),
        _unit(),
        _occupancy(),
        ForeignKeyConstraint(
            ["society_id", "pass_id"], ["visitors.pass.society_id", "visitors.pass.id"]
        ),
        CheckConstraint(
            "kind IN ('guest', 'delivery', 'cab', 'service', 'emergency')", name="kind"
        ),
        CheckConstraint(
            "status IN ('waiting', 'unanswered', 'approved', 'keep_parcel', 'refused', "
            "'at_gate', 'inside', 'left', 'collected', 'gone')",
            name="status",
        ),
        CheckConstraint(
            "basis IN ('resident', 'pass', 'choice', 'called', 'supervisor', 'guard', "
            "'society', 'emergency')",
            name="basis",
        ),
        CheckConstraint("people_count BETWEEN 1 AND 50", name="people_count"),
        CheckConstraint("occupancy_id IS NULL OR unit_id IS NOT NULL", name="occupancy"),
        # An exit needs an entry, and nobody comes in without a stated ground.
        CheckConstraint(
            "(status IN ('inside', 'left')) = (entered_at IS NOT NULL)", name="entered"
        ),
        CheckConstraint(
            "basis IS NOT NULL OR status IN ('waiting', 'unanswered', 'gone')", name="ground"
        ),
        CheckConstraint(
            "(status IN ('left', 'collected', 'gone')) = (ended_at IS NOT NULL)", name="ended"
        ),
        CheckConstraint(
            "basis IS NULL OR basis NOT IN ('called', 'supervisor') OR reason IS NOT NULL",
            name="reason",
        ),
        Index(
            "ix_gate_entry_open",
            "society_id",
            "id",
            postgresql_where=text("ended_at IS NULL"),
        ),
        Index("ix_gate_entry_occupancy_id", "society_id", "occupancy_id", "id"),
        Index("ix_gate_entry_unit_id", "society_id", "unit_id", "id"),
        Index("ix_gate_entry_ended_at", "society_id", "ended_at"),
        Index("ix_gate_entry_pass_id", "society_id", "pass_id"),
        Index("ix_gate_entry_old", "society_id", "updated_at"),
        _IN_SCHEMA,
    )

    gate_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    unit_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # Whose visitor it is. The next household in the flat does not see it.
    occupancy_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    pass_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    visitor_name: Mapped[str | None] = mapped_column(Text)
    company: Mapped[str | None] = mapped_column(Text)
    people_count: Mapped[int] = mapped_column(Integer)
    vehicle_number: Mapped[str | None] = mapped_column(Text)
    # Empty when nobody could be asked in the app.
    answer_by: Mapped[datetime | None] = mapped_column(Instant)
    basis: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    answered_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    answered_at: Mapped[datetime | None] = mapped_column(Instant)
    entered_at: Mapped[datetime | None] = mapped_column(Instant)
    ended_at: Mapped[datetime | None] = mapped_column(Instant)


class Incident(EditedRow, Base):
    """Something that a guard reported. `created_by` is the guard."""

    __tablename__ = "incident"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _gate(),
        CheckConstraint(
            "kind IN ('stranger', 'theft', 'damage', 'quarrel', 'accident', 'fire_or_gas', "
            "'other')",
            name="kind",
        ),
        CheckConstraint("(closed_at IS NULL) = (outcome IS NULL)", name="closed"),
        _IN_SCHEMA,
    )

    gate_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    # What was done about it.
    outcome: Mapped[str | None] = mapped_column(Text)
    closed_at: Mapped[datetime | None] = mapped_column(Instant)
    closed_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
