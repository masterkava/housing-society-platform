import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from app.core.fields import Day, Label, Money, Name, Reason, ShortText, Version
from app.core.http import ApiModel
from app.modules.platform.public import MemberClass
from app.modules.property.domain.register import (
    CertificateEnd,
    LegalBasis,
    OccupancyKind,
    PoliceCheck,
    RegisterPart,
    Relationship,
    SlotKind,
    UnitPower,
    VehicleKind,
)
from app.modules.society.public import MeasurementKind, UnitKind

Phone = Annotated[str | None, Field(max_length=30, repr=False)]
Email = Annotated[str | None, Field(max_length=254, repr=False)]
ShareNumber = Annotated[int, Field(ge=1, le=1_000_000)]


class PersonView(ApiModel):
    id: uuid.UUID
    display_name: str


# Ownership


class OwnerInput(ApiModel):
    party_id: uuid.UUID
    numerator: ShareNumber | None = Field(
        default=None, description="One third is 1 and 3. Leave both out when the deed says nothing"
    )
    denominator: ShareNumber | None = None


class OwnershipInput(ApiModel):
    owners: Annotated[list[OwnerInput], Field(min_length=1, max_length=20)]
    primary_party_id: uuid.UUID = Field(description="The owner whom the office talks to")
    since: Day | None = Field(
        default=None, description="Left out only for the first entry, when nobody knows"
    )
    basis: LegalBasis
    document: ShortText | None = None


class OwnershipCorrection(OwnershipInput):
    reason: Reason


class OwnerView(PersonView):
    numerator: int | None
    denominator: int | None


class OwnershipView(ApiModel):
    id: uuid.UUID
    since: date | None
    until: date | None = Field(description="The first day on which it no longer holds")
    basis: LegalBasis
    document: str | None
    primary_party_id: uuid.UUID
    owners: list[OwnerView]


# Occupancy


class LeaseInput(ApiModel):
    starts: Day
    ends: Day
    document: ShortText | None = None
    police_check: PoliceCheck = PoliceCheck.NOT_STARTED


class LeaseChange(LeaseInput):
    version: Version | None = Field(default=None, description="Left out for the first one")


class LeaseView(ApiModel):
    version: int
    starts: date
    ends: date
    document: str | None
    police_check: PoliceCheck


class OccupantInput(ApiModel):
    party_id: uuid.UUID
    relationship: Relationship


class OccupancyInput(ApiModel):
    kind: OccupancyKind
    primary_party_id: uuid.UUID
    since: Day | None = None
    until: Day | None = None
    household: Annotated[int, Field(ge=1, le=9)] = 1
    children_count: Annotated[int, Field(ge=0, le=30)] = 0
    others: Annotated[list[OccupantInput], Field(max_length=30)] = Field(default=[])
    lease: LeaseInput | None = None


class EndInput(ApiModel):
    on: Day = Field(description="The first day on which it no longer holds")
    reason: Reason


class OccupantView(PersonView):
    occupant_id: uuid.UUID
    relationship: Relationship
    since: date | None
    until: date | None
    is_me: bool = False


class VehicleView(ApiModel):
    id: uuid.UUID
    kind: VehicleKind
    registration_number: str
    until: date | None


class DelegationView(ApiModel):
    id: uuid.UUID
    party_id: uuid.UUID
    power: UnitPower
    until: date | None


class OccupancyView(ApiModel):
    id: uuid.UUID
    kind: OccupancyKind
    household: int
    primary: PersonView
    children_count: int
    since: date | None
    until: date | None
    end_reason: str | None
    lease: LeaseView | None
    occupants: list[OccupantView]
    vehicles: list[VehicleView]
    delegations: list[DelegationView]


class PersonAtHomeInput(ApiModel):
    """An adult. Children are counted and never named."""

    party_id: uuid.UUID | None = Field(default=None, description="Only for the society's office")
    display_name: Name | None = None
    phone: Phone = None
    relationship: Relationship


class ChildrenInput(ApiModel):
    children_count: Annotated[int, Field(ge=0, le=30)]


class VehicleInput(ApiModel):
    kind: VehicleKind
    registration_number: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=4, max_length=20)
    ]


class DelegationInput(ApiModel):
    party_id: uuid.UUID
    power: UnitPower


# Members and certificates


class MemberInput(ApiModel):
    party_id: uuid.UUID
    member_class: MemberClass
    register_number: Label
    holder_order: Annotated[int, Field(ge=1, le=20)] = 1
    since: Day | None = None


class MemberView(ApiModel):
    id: uuid.UUID
    party: PersonView
    member_class: MemberClass
    register_number: str
    holder_order: int
    since: date | None
    until: date | None
    end_reason: str | None


class ListedMember(MemberView):
    unit_id: uuid.UUID
    unit_label: str


class MemberPage(ApiModel):
    items: list[ListedMember]
    next_cursor: str | None


class CertificateInput(ApiModel):
    number: Label
    shares: Annotated[int, Field(ge=1, le=1_000_000)]
    first_share: Annotated[int, Field(ge=1, le=1_000_000_000)] | None = None
    last_share: Annotated[int, Field(ge=1, le=1_000_000_000)] | None = None
    holders: Annotated[list[uuid.UUID], Field(min_length=1, max_length=20)] = Field(
        description="In the order printed on the certificate"
    )
    since: Day | None = None


class CertificateEndInput(EndInput):
    ended_as: CertificateEnd


class CertificateView(ApiModel):
    id: uuid.UUID
    number: str
    shares: int
    first_share: int | None
    last_share: int | None
    holders: list[PersonView]
    since: date | None
    until: date | None
    ended_as: CertificateEnd | None


class RegisteredMember(ListedMember):
    certificates: list[CertificateView]


class MemberRegister(ApiModel):
    items: list[RegisteredMember]


class MemberList(ApiModel):
    as_of: date
    items: list[ListedMember]


# One flat, and all flats


class UnitParkingView(ApiModel):
    slot_id: uuid.UUID
    label: str
    since: date | None
    until: date | None


class UnitRegisterView(ApiModel):
    unit_id: uuid.UUID
    unit_label: str
    ownership: list[OwnershipView] = Field(description="Newest first, with earlier owners")
    occupancies: list[OccupancyView] = Field(description="Newest first, with earlier residents")
    members: list[MemberView] = Field(description="Empty for those who may not see the register")
    certificates: list[CertificateView]
    parking: list[UnitParkingView]


class RegisterLineView(ApiModel):
    unit_id: uuid.UUID
    label: str
    node_id: uuid.UUID | None
    floor_label: str | None
    owners: list[str]
    lived_in_by: OccupancyKind | None = Field(description="Empty when nobody lives there")
    residents: list[str]


class PartyFlatView(ApiModel):
    party_id: uuid.UUID
    unit_id: uuid.UUID
    label: str
    owns: bool
    lives_there: bool


class PartyFlatList(ApiModel):
    items: list[PartyFlatView]


class RegisterPage(ApiModel):
    items: list[RegisterLineView]
    next_cursor: str | None


class ConfirmationInput(ApiModel):
    part: RegisterPart
    note: ShortText | None = None


class ConfirmationView(ApiModel):
    part: RegisterPart
    records_now: int
    records: int | None = Field(description="How many there were when it was confirmed")
    confirmed_at: datetime | None
    note: str | None


class ConfirmationList(ApiModel):
    items: list[ConfirmationView]


# Parking


class SlotInput(ApiModel):
    label: Label
    kind: SlotKind = SlotKind.COVERED
    node_id: uuid.UUID | None = None


class SlotBatch(ApiModel):
    items: Annotated[list[SlotInput], Field(min_length=1, max_length=300)]


class SlotView(ApiModel):
    id: uuid.UUID
    label: str
    kind: SlotKind
    node_id: uuid.UUID | None
    unit_id: uuid.UUID | None
    unit_label: str | None
    since: date | None
    until: date | None


class SlotList(ApiModel):
    items: list[SlotView]


class AllotInput(ApiModel):
    unit_id: uuid.UUID
    since: Day


class ReasonInput(ApiModel):
    reason: Reason


# Import


class ImportRow(ApiModel):
    """One person in one flat."""

    flat: Label
    building: Label | None = None
    floor: Label | None = None
    kind: UnitKind = UnitKind.FLAT
    part: Literal["owner", "tenant", "family"]
    name: Name
    phone: Phone = None
    email: Email = None
    since: Day | None = None
    share: Annotated[str, StringConstraints(pattern=r"^[1-9]\d{0,5}/[1-9]\d{0,5}$")] | None = Field(
        default=None, description="For example 1/3"
    )
    lives_here: bool = Field(default=False, description="For an owner")
    relationship: Relationship = Relationship.OTHER
    member_class: MemberClass | None = None
    register_number: Label | None = None
    holder_order: Annotated[int, Field(ge=1, le=20)] | None = None
    certificate_number: Label | None = None
    certificate_shares: Annotated[int, Field(ge=1, le=1_000_000)] | None = None
    area: Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=2)] | None = Field(
        default=None, description="Square feet. Like the amounts, said once for the flat or alike"
    )
    arrears: Money | None = Field(default=None, description="Unpaid charges in the old books")
    arrears_interest: Money | None = None
    arrears_since: Day | None = Field(default=None, description="When the oldest was due")
    advance: Money | None = Field(default=None, description="Paid in advance in the old books")


class ImportInput(ApiModel):
    dry_run: bool = Field(description="Check everything and save nothing")
    area_kind: (
        Literal[
            MeasurementKind.CARPET,
            MeasurementKind.BUILT_UP,
            MeasurementKind.SUPER_BUILT_UP,
        ]
        | None
    ) = Field(default=None, description="Needed as soon as a row has an area")
    rows: Annotated[list[ImportRow], Field(min_length=1, max_length=2000)]


class ImportView(ApiModel):
    saved: bool
    flats: int
    people: int
    owners: int
    members: int
    certificates: int
    let_flats: int
    owner_occupied_flats: int
    empty_flats: int
    areas: int
    flats_owing: int
    owed: Decimal = Field(description="Without interest. To compare with the list's own total")
    interest_owed: Decimal
    flats_in_advance: int
    paid_in_advance: Decimal
    new_buildings: list[str]


# Homes


class HomeOwnershipView(ApiModel):
    since: date | None
    owners: list[OwnerView]


class LetView(ApiModel):
    occupancy_id: uuid.UUID
    kind: OccupancyKind
    resident: PersonView
    since: date | None
    lease: LeaseView | None
    delegations: list[DelegationView]


class HomeView(ApiModel):
    unit_id: uuid.UUID
    unit_label: str
    building: str | None
    floor_label: str | None
    acting_for: PersonView | None = Field(description="Set when you see this for somebody else")
    ownership: HomeOwnershipView | None = Field(description="When you are an owner")
    household: OccupancyView | None = Field(description="When you live there")
    let_to: LetView | None = Field(description="When you own it and somebody else lives there")
    parking: list[str]
    may_as_owner: list[str]
    may_at_home: list[str]


class HomeList(ApiModel):
    items: list[HomeView]
