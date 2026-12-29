import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, BeforeValidator, Field, PlainSerializer, StringConstraints

from app.core.fields import Day, Label, ShortText, Version
from app.core.http import ApiModel
from app.modules.platform.public import MemberClass, OrganisationType
from app.modules.society.domain.structure import MeasurementKind, NodeKind, UnitKind


def _tidy(value: object) -> object:
    return value.strip().upper() if isinstance(value, str) else value


# Tidied before the pattern is checked, so that small letters are welcome.
Tidy = BeforeValidator(_tidy)
Pan = Annotated[str, Tidy, StringConstraints(pattern=r"^[A-Z]{5}[0-9]{4}[A-Z]$")]
Gstin = Annotated[
    str,
    Tidy,
    StringConstraints(pattern=r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]$"),
]
PinCode = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[1-9][0-9]{5}$")]
Money = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=2)]


def _whole_or_short(value: Decimal) -> str:
    return f"{value.normalize():f}"


Quantity = Annotated[Decimal, PlainSerializer(_whole_or_short, return_type=str)]


class ProfileInput(ApiModel):
    version: Version | None = Field(
        default=None, description="Left out when the details are saved for the first time"
    )
    legal_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)
    ]
    registration_number: ShortText | None = None
    address: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=500)]
        | None
    ) = None
    pin_code: PinCode | None = None
    pan: Pan | None = None
    gstin: Gstin | None = None
    financial_year_start_month: Annotated[int, Field(ge=1, le=12)] = 4


class JurisdictionView(ApiModel):
    key: str
    version: int
    member_classes: list[MemberClass]
    issues_share_certificates: bool
    first_holder_votes: bool
    transfer_needs_clear_dues: bool
    confirmed_by_lawyer: bool


class ProfileDetails(ApiModel):
    version: int
    legal_name: str
    registration_number: str | None
    address: str | None
    pin_code: str | None
    pan: str | None
    gstin: str | None
    financial_year_start_month: int
    updated_at: datetime


class SocietyProfileView(ApiModel):
    name: str
    organisation_type: OrganisationType
    state_code: str
    details: ProfileDetails | None
    jurisdiction: JurisdictionView


class NodeInput(ApiModel):
    kind: NodeKind
    name: Label
    parent_id: uuid.UUID | None = None
    has_lift: bool = False


class NodeChange(ApiModel):
    version: Version
    name: Label
    parent_id: uuid.UUID | None
    has_lift: bool


class NodeView(ApiModel):
    id: uuid.UUID
    version: int
    kind: NodeKind
    name: str
    parent_id: uuid.UUID | None
    has_lift: bool


class ListedNode(NodeView):
    unit_count: int = Field(description="Current flats directly in it, not in the wings inside")


class NodeList(ApiModel):
    items: list[ListedNode]


class UnitInput(ApiModel):
    label: Label
    kind: UnitKind = UnitKind.FLAT
    node_id: uuid.UUID | None = None
    floor_label: Label | None = None
    construction_cost: Money | None = None


class UnitBatch(ApiModel):
    items: Annotated[list[UnitInput], Field(min_length=1, max_length=300)]


class UnitChange(ApiModel):
    version: Version
    label: Label
    kind: UnitKind
    node_id: uuid.UUID | None
    floor_label: Label | None
    construction_cost: Money | None


class UnitView(ApiModel):
    id: uuid.UUID
    version: int
    label: str
    kind: UnitKind
    node_id: uuid.UUID | None
    floor_label: str | None
    construction_cost: Decimal | None
    started_on: date | None
    ended_on: date | None


class UnitList(ApiModel):
    items: list[UnitView]


class UnitPage(ApiModel):
    items: list[UnitView]
    next_cursor: str | None


def _positive(value: Decimal) -> Decimal:
    if value <= 0:
        raise ValueError("Enter a number above zero")
    return value


class MeasurementInput(ApiModel):
    kind: MeasurementKind
    value: Annotated[Decimal, Field(max_digits=12, decimal_places=6), AfterValidator(_positive)]
    source: ShortText = Field(description="Where the number comes from, for example the agreement")
    valid_from: Day


class MeasurementView(ApiModel):
    kind: MeasurementKind
    value: Quantity
    measured_in: str
    source: str
    valid_from: date | None
    valid_until: date | None = Field(description="The first day on which it no longer holds")


class UnitDetail(UnitView):
    measurements: list[MeasurementView]
