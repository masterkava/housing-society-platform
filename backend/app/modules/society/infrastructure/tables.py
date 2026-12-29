import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import DATERANGE, ExcludeConstraint, Range
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, DataClass, data_class
from app.core.tables import EditedRow, Instant, SocietyRow

_IN_SCHEMA = {"schema": "society", "info": data_class(DataClass.SOCIETY)}


class SocietyProfile(EditedRow, Base):
    """What the society says about itself. The registry holds its short name and its status."""

    __tablename__ = "society"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        UniqueConstraint("society_id"),
        CheckConstraint("financial_year_start_month BETWEEN 1 AND 12", name="financial_year"),
        _IN_SCHEMA,
    )

    legal_name: Mapped[str] = mapped_column(Text)
    registration_number: Mapped[str | None] = mapped_column(Text)
    address: Mapped[str | None] = mapped_column(Text)
    pin_code: Mapped[str | None] = mapped_column(Text)
    pan: Mapped[str | None] = mapped_column(Text)
    gstin: Mapped[str | None] = mapped_column(Text)
    financial_year_start_month: Mapped[int] = mapped_column(Integer)
    # The legal defaults that the society has adopted (ADR-019).
    jurisdiction_key: Mapped[str] = mapped_column(Text)
    jurisdiction_version: Mapped[int] = mapped_column(Integer)


class StructureNode(EditedRow, Base):
    __tablename__ = "structure_node"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "parent_id"],
            ["society.structure_node.society_id", "society.structure_node.id"],
        ),
        CheckConstraint("kind IN ('phase', 'tower', 'building', 'wing')", name="kind"),
        CheckConstraint("parent_id IS DISTINCT FROM id", name="parent"),
        Index(
            "uq_structure_node_name",
            "society_id",
            "parent_id",
            "sort_key",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=text("removed_at IS NULL"),
        ),
        _IN_SCHEMA,
    )

    parent_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    sort_key: Mapped[str] = mapped_column(Text(collation="C"))
    has_lift: Mapped[bool]
    removed_at: Mapped[datetime | None] = mapped_column(Instant)


class Unit(EditedRow, Base):
    __tablename__ = "unit"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "node_id"],
            ["society.structure_node.society_id", "society.structure_node.id"],
        ),
        CheckConstraint("kind IN ('flat', 'villa', 'row_house', 'shop', 'office')", name="kind"),
        CheckConstraint("ended_on >= started_on", name="period"),
        CheckConstraint("construction_cost >= 0", name="construction_cost"),
        # Two current units never look the same. An ended one gives its label free.
        Index(
            "uq_unit_label",
            "society_id",
            "sort_key",
            unique=True,
            postgresql_where=text("ended_on IS NULL"),
        ),
        Index("ix_unit_node", "society_id", "node_id", "sort_key"),
        _IN_SCHEMA,
    )

    node_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(Text)
    label: Mapped[str] = mapped_column(Text)
    sort_key: Mapped[str] = mapped_column(Text(collation="C"))
    floor_label: Mapped[str | None] = mapped_column(Text)
    # The base of the sinking and repair fund rates in Maharashtra.
    construction_cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    started_on: Mapped[date | None] = mapped_column(Date)
    ended_on: Mapped[date | None] = mapped_column(Date)


class UnitMeasurement(SocietyRow, Base):
    __tablename__ = "unit_measurement"
    __table_args__ = (
        UniqueConstraint("society_id", "id"),
        ForeignKeyConstraint(
            ["society_id", "unit_id"], ["society.unit.society_id", "society.unit.id"]
        ),
        CheckConstraint(
            "kind IN ('carpet', 'built_up', 'super_built_up', 'private', 'undivided_share',"
            " 'water_inlets_15_mm', 'water_inlets_20_mm', 'water_inlets_25_mm')",
            name="kind",
        ),
        CheckConstraint("value > 0", name="value"),
        ExcludeConstraint(
            ("society_id", "="),
            ("unit_id", "="),
            ("kind", "="),
            ("period", "&&"),
            using="gist",
            where=text("superseded_at IS NULL"),
            name="ex_unit_measurement_period",
        ),
        _IN_SCHEMA,
    )

    unit_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(Text)
    value: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    source: Mapped[str] = mapped_column(Text)
    period: Mapped[Range[date]] = mapped_column(DATERANGE)
    created_at: Mapped[datetime] = mapped_column(Instant)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    superseded_at: Mapped[datetime | None] = mapped_column(Instant)
