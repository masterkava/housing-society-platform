import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import Field

from app.core.fields import Day, Name, Reason, ShortText, Version
from app.core.http import ApiModel
from app.modules.property.public import Relationship
from app.modules.residency.domain.lifecycle import CheckKind, CheckState, Status

Kind = Literal["let", "company"]


class ApplicantInput(ApiModel):
    """An adult. Children are counted and never named."""

    name: Name
    relationship: Relationship = Field(
        default=Relationship.OTHER, description="To the tenant. Not used for the first person"
    )
    phone: Annotated[str | None, Field(max_length=30, repr=False)] = Field(
        default=None, description="In a change, leave out both to keep what is there"
    )
    email: Annotated[str | None, Field(max_length=254, repr=False)] = None


class ApplicationInput(ApiModel):
    kind: Kind = "let"
    starts_on: Day
    ends_on: Day
    agreement: ShortText | None = None
    children_count: Annotated[int, Field(ge=0, le=30)] = 0
    people: Annotated[list[ApplicantInput], Field(min_length=1, max_length=20)] = Field(
        description="The tenant first"
    )


class NewApplication(ApplicationInput):
    hand_in: bool = Field(default=True, description="Otherwise it stays a draft")


class ApplicationChange(ApplicationInput):
    version: Version


class ConfirmInput(ApiModel):
    document: ShortText | None = Field(
        default=None, description="For the office: the owner's letter"
    )


class ApplicationReason(ApiModel):
    reason: Reason


class CheckInput(ApiModel):
    kind: CheckKind
    state: CheckState
    note: ShortText | None = None


class MoveInInput(ApiModel):
    on: Day
    note: ShortText | None = None


class ApplicantView(ApiModel):
    name: str
    relationship: Relationship
    contact_hints: list[str]


class CheckView(ApiModel):
    kind: CheckKind
    state: CheckState
    note: str | None
    updated_at: datetime


class StepView(ApiModel):
    status: Status
    reason: str | None
    at: datetime


class ApplicationSummary(ApiModel):
    id: uuid.UUID
    unit_id: uuid.UUID
    unit_label: str
    tenant: str
    status: Status
    starts_on: date
    ends_on: date
    updated_at: datetime


class ApplicationList(ApiModel):
    items: list[ApplicationSummary]
    next_cursor: str | None = None


class ApplicationView(ApplicationSummary):
    version: int
    kind: Kind
    agreement: str | None
    children_count: int
    people: list[ApplicantView]
    confirmed_at: datetime | None = Field(description="When the owner agreed")
    confirmation_document: str | None
    moved_in_on: date | None
    checks: list[CheckView]
    steps: list[StepView]
