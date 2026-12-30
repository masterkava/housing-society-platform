import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, StringConstraints

from app.core.fields import Label, Name, Reason, ShortText, Version
from app.core.http import ApiModel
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
