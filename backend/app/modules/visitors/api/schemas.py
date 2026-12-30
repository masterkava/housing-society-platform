import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, StringConstraints

from app.core.fields import Label, Name, Reason, ShortText, Version
from app.core.http import ApiModel
from app.modules.visitors.domain.helpers import HelperKind, LinkStatus
from app.modules.visitors.domain.visits import (
    DeliveryChoice,
    EntryBasis,
    GateAnswer,
    IncidentKind,
    NoAnswer,
    VisitKind,
    VisitStatus,
)

People = Annotated[int, Field(ge=1, le=50)]
Plate = Annotated[str, StringConstraints(strip_whitespace=True, min_length=4, max_length=16)]
Code = Annotated[str, StringConstraints(pattern=r"^[0-9]{6}$")]
HelperNumber = Annotated[str, StringConstraints(pattern=r"^[0-9]{5}$")]
PassKind = Literal["guest", "delivery", "cab", "service"]


# The gate. Fields here are all that a guard's device ever receives.


class GateName(ApiModel):
    id: uuid.UUID
    name: str


class GateVisitView(ApiModel):
    id: uuid.UUID
    kind: VisitKind
    status: VisitStatus
    visitor_name: str | None
    company: str | None
    people_count: int
    vehicle_number: str | None
    unit_label: str | None
    building: str | None
    host: str | None
    arrived_at: datetime
    answer_by: datetime | None = Field(
        description="Empty when nobody in the flat could be asked in the app"
    )
    basis: EntryBasis | None
    without_answer: Literal["called", "supervisor"] | None = Field(
        description="On whose word the guard may let them in now, if the flat does not answer"
    )
    entered_at: datetime | None
    ended_at: datetime | None


class GatePassView(ApiModel):
    id: uuid.UUID
    kind: PassKind
    visitor_name: str
    people_left: int
    vehicle_number: str | None
    unit_label: str
    building: str | None
    host: str | None
    valid_from: datetime
    valid_until: datetime


class GateBoard(ApiModel):
    now: datetime
    gates: list[GateName]
    visits: list[GateVisitView]
    expected: list[GatePassView]


class GateHouseholdView(ApiModel):
    occupancy_id: uuid.UUID
    host: str


class GateFlatView(ApiModel):
    unit_id: uuid.UUID
    label: str
    building: str | None
    households: list[GateHouseholdView]


class GateFlatList(ApiModel):
    items: list[GateFlatView]


class VisitInput(ApiModel):
    kind: VisitKind
    unit_id: uuid.UUID | None = Field(default=None, description="Empty for the society itself")
    occupancy_id: uuid.UUID | None = Field(
        default=None, description="Needed where several households share the flat"
    )
    visitor_name: Name | None = None
    company: Label | None = None
    people_count: People = 1
    vehicle_number: Plate | None = None
    gate_id: uuid.UUID | None = None


class VisitMove(ApiModel):
    to: Literal["inside", "at_gate", "left", "collected", "gone"]
    reason: Reason | None = Field(
        default=None, description="Who said yes, when the flat did not answer in the app"
    )


class CodeInput(ApiModel):
    code: Code


class PassEntryInput(ApiModel):
    people_count: People = 1
    vehicle_number: Plate | None = None
    gate_id: uuid.UUID | None = None


class IncidentInput(ApiModel):
    kind: IncidentKind
    description: Reason
    gate_id: uuid.UUID | None = None


class GateIncidentView(ApiModel):
    id: uuid.UUID
    kind: IncidentKind
    description: str
    gate: str | None
    reported_by: str | None
    reported_at: datetime


class GateIncidentList(ApiModel):
    items: list[GateIncidentView]


class GateHelperView(ApiModel):
    id: uuid.UUID
    number: str
    name: str
    kind: HelperKind
    flats: list[str]
    entered_at: datetime | None = Field(
        description="Of the stay of now, or of one that ended in the last 12 hours"
    )
    left_at: datetime | None = Field(description="Empty while they are inside")


class GateHelperBoard(ApiModel):
    now: datetime
    inside: list[GateHelperView]
    others: list[GateHelperView]
    more: bool = Field(description="Only a search by name, number or flat finds the rest")


class HelperGate(ApiModel):
    gate_id: uuid.UUID | None = None


class HelperExit(ApiModel):
    seen: bool = Field(default=True, description="False if they left earlier and nobody knows when")


# At home


class VisitView(ApiModel):
    id: uuid.UUID
    kind: VisitKind
    status: VisitStatus
    visitor_name: str | None
    company: str | None
    people_count: int
    vehicle_number: str | None
    unit_label: str | None
    gate: str | None
    arrived_at: datetime
    answer_by: datetime | None
    basis: EntryBasis | None
    reason: str | None
    answered_by: str | None
    entered_at: datetime | None
    ended_at: datetime | None


class VisitList(ApiModel):
    items: list[VisitView]
    next_cursor: str | None


class VisitorPassView(ApiModel):
    id: uuid.UUID
    kind: PassKind
    visitor_name: str
    people_count: int
    admitted: int
    vehicle_number: str | None
    unit_label: str
    valid_from: datetime
    valid_until: datetime
    code: str


class VisitorHomeView(ApiModel):
    occupancy_id: uuid.UUID
    unit_label: str
    deliveries: DeliveryChoice


class MyVisitorsView(ApiModel):
    homes: list[VisitorHomeView]
    open: list[VisitView]
    passes: list[VisitorPassView]


class AnswerInput(ApiModel):
    answer: GateAnswer


class PassInput(ApiModel):
    kind: PassKind = "guest"
    visitor_name: Name
    people_count: People = 1
    vehicle_number: Plate | None = None
    valid_from: AwareDatetime
    valid_until: AwareDatetime = Field(description="At most 24 hours after the start")


class DeliveryChoiceInput(ApiModel):
    choice: DeliveryChoice


class HelperStayView(ApiModel):
    entered_at: datetime
    left_at: datetime | None
    exit_missed: bool = Field(description="They have left, but nobody wrote down when")


class HelperHomeView(ApiModel):
    occupancy_id: uuid.UUID
    unit_label: str


class MyHelperView(ApiModel):
    id: uuid.UUID = Field(description="Of the helper together with this flat")
    occupancy_id: uuid.UUID
    unit_label: str
    number: str = Field(description="With it, another flat finds the same person")
    name: str
    kind: HelperKind
    status: LinkStatus
    tell: bool = Field(description="Whether the household gets a message each time")
    since: datetime | None
    until: datetime | None
    latest: HelperStayView | None


class MyHelpersView(ApiModel):
    homes: list[HelperHomeView]
    helpers: list[MyHelperView]


class NewHelper(ApiModel):
    name: Name
    kind: HelperKind


class HelperNumberInput(ApiModel):
    number: HelperNumber


class FoundHelper(ApiModel):
    name: str
    kind: HelperKind


class ProposalAnswer(ApiModel):
    works_here: bool


class HelperMessages(ApiModel):
    tell: bool


class HelperDayView(ApiModel):
    day: date
    stays: list[HelperStayView]


class HelperMonthView(ApiModel):
    helper: MyHelperView
    month: str
    days: list[HelperDayView] = Field(description="Only the days on which they came")


# The office


class LogEntryView(VisitView):
    recorded_by: str | None


class VisitLog(ApiModel):
    items: list[LogEntryView]
    next_cursor: str | None


class GateView(ApiModel):
    id: uuid.UUID
    version: int
    name: str
    in_use: bool


class GateSettingsView(ApiModel):
    version: int | None = Field(description="Of the rule. Empty while the defaults hold")
    no_answer: NoAnswer
    answer_minutes: int
    gates: list[GateView]


class RuleInput(ApiModel):
    version: Version | None = None
    no_answer: NoAnswer
    answer_minutes: Annotated[int, Field(ge=1, le=15)]


class NewGate(ApiModel):
    name: ShortText


class GateChange(NewGate):
    version: Version
    in_use: bool


class IncidentView(GateIncidentView):
    outcome: str | None
    closed_at: datetime | None


class IncidentList(ApiModel):
    items: list[IncidentView]
    next_cursor: str | None


class OutcomeInput(ApiModel):
    outcome: Reason


class HelperFlatView(ApiModel):
    id: uuid.UUID
    unit_label: str
    building: str | None
    status: LinkStatus


class HelperView(ApiModel):
    id: uuid.UUID
    version: int
    number: str
    name: str
    kind: HelperKind
    flats: list[HelperFlatView]
    inside_since: datetime | None
    added_by: str | None
    added_at: datetime
    ended_at: datetime | None
    ended_reason: str | None


class HelperList(ApiModel):
    items: list[HelperView]
    next_cursor: str | None


class HelperChange(NewHelper):
    version: Version


class HelperEnd(ApiModel):
    reason: Reason


class HelperFlatInput(ApiModel):
    unit_id: uuid.UUID
    occupancy_id: uuid.UUID | None = Field(
        default=None, description="Needed where several households share the flat"
    )


class OfficeStayView(HelperStayView):
    id: uuid.UUID
    gate: str | None


class OfficeStayList(ApiModel):
    items: list[OfficeStayView]
    next_cursor: str | None
