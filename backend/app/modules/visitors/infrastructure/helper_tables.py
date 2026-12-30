import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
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
from app.core.tables import EditedRow, Instant

_IN_SCHEMA = {"schema": "visitors", "info": data_class(DataClass.SOCIETY)}


def _helper() -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["society_id", "helper_id"], ["visitors.helper.society_id", "visitors.helper.id"]
    )


class Helper(EditedRow, Base):
    """A maid, cook or driver. One row for all the flats that the person works for."""

    __tablename__ = "helper"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        UniqueConstraint("society_id", "number", name="uq_helper_number"),
        CheckConstraint("number ~ '^[0-9]{5}$'", name="number"),
        CheckConstraint(
            "kind IN ('maid', 'cook', 'driver', 'nanny', 'carer', 'car_cleaner', 'other')",
            name="kind",
        ),
        CheckConstraint("(ended_at IS NULL) = (ended_reason IS NULL)", name="ended"),
        Index("ix_helper_sort_key", "society_id", "sort_key", "id"),
        _IN_SCHEMA,
    )

    # What the helper tells the guard, or another flat. Shorter than the code of a pass, so that the
    # two are not mixed up.
    number: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    sort_key: Mapped[str] = mapped_column(Text(collation="C"))
    kind: Mapped[str] = mapped_column(Text)
    # The society does not want this person in any more.
    ended_at: Mapped[datetime | None] = mapped_column(Instant)
    ended_reason: Mapped[str | None] = mapped_column(Text)


class HelperFlat(EditedRow, Base):
    """A helper works for a household. It ends with the household, as a pass does."""

    __tablename__ = "helper_flat"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _helper(),
        ForeignKeyConstraint(
            ["society_id", "unit_id"], ["society.unit.society_id", "society.unit.id"]
        ),
        ForeignKeyConstraint(
            ["society_id", "occupancy_id"],
            ["property.occupancy.society_id", "property.occupancy.id"],
        ),
        CheckConstraint("status IN ('proposed', 'active', 'declined', 'ended')", name="status"),
        CheckConstraint(
            "(status IN ('active', 'ended')) = (started_at IS NOT NULL)", name="started"
        ),
        CheckConstraint("(status IN ('declined', 'ended')) = (ended_at IS NOT NULL)", name="ended"),
        Index(
            "uq_helper_flat_open",
            "society_id",
            "helper_id",
            "occupancy_id",
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
        ),
        Index("ix_helper_flat_occupancy_id", "society_id", "occupancy_id"),
        _IN_SCHEMA,
    )

    helper_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    unit_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    occupancy_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    status: Mapped[str] = mapped_column(Text)
    # Whether the household wants a message each time.
    tell: Mapped[bool] = mapped_column(Boolean)
    # The household sees the attendance between these two, and nothing before or after.
    started_at: Mapped[datetime | None] = mapped_column(Instant)
    ended_at: Mapped[datetime | None] = mapped_column(Instant)


class HelperStay(EditedRow, Base):
    """From coming in to leaving. `created_by` is the guard. It names no flat, because the gate
    does not know where a helper goes first."""

    __tablename__ = "helper_stay"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        _helper(),
        ForeignKeyConstraint(
            ["society_id", "gate_id"], ["visitors.gate.society_id", "visitors.gate.id"]
        ),
        CheckConstraint("left_at >= entered_at", name="left"),
        CheckConstraint("NOT (exit_missed AND left_at IS NOT NULL)", name="exit_missed"),
        # Nobody is inside twice.
        Index(
            "uq_helper_stay_inside",
            "society_id",
            "helper_id",
            unique=True,
            postgresql_where=text("left_at IS NULL AND NOT exit_missed"),
        ),
        Index("ix_helper_stay_helper_id", "society_id", "helper_id", "entered_at"),
        _IN_SCHEMA,
    )

    helper_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    gate_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    entered_at: Mapped[datetime] = mapped_column(Instant)
    left_at: Mapped[datetime | None] = mapped_column(Instant)
    # They have left, but nobody wrote down when.
    exit_missed: Mapped[bool] = mapped_column(Boolean)
