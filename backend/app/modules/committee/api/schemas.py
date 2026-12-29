import uuid
from datetime import date

from pydantic import Field

from app.core.fields import Day, Reason, ShortText, Version
from app.core.http import ApiModel
from app.modules.committee.domain.offices import HoldingKind, Office, TermBasis


class OfficeHolderView(ApiModel):
    office: Office
    kind: HoldingKind
    display_name: str
    since: date | None
    until: date | None


class CommitteeView(ApiModel):
    """What everybody in the society may know."""

    in_office_since: date | None
    planned_end: date | None
    holders: list[OfficeHolderView]


class TermInput(ApiModel):
    starts_on: Day
    planned_end: Day | None = Field(
        default=None, description="A reminder. Nobody loses access on this day"
    )
    basis: TermBasis
    document: ShortText | None = None


class TermUpdate(TermInput):
    version: Version


class TermView(ApiModel):
    id: uuid.UUID
    version: int
    starts_on: date
    planned_end: date | None
    basis: TermBasis
    document: str | None


class HoldingInput(ApiModel):
    term_id: uuid.UUID
    party_id: uuid.UUID
    office: Office
    kind: HoldingKind = HoldingKind.ELECTED
    since: Day
    until: Day | None = Field(default=None, description="Needed for somebody acting")
    reason: Reason = Field(description="The resolution or result")


class DecisionInput(ApiModel):
    reason: Reason


class EndHoldingInput(DecisionInput):
    on: Day | None = Field(default=None, description="Today, if left out")


class HoldingView(ApiModel):
    id: uuid.UUID
    term_id: uuid.UUID
    party_id: uuid.UUID
    display_name: str
    signs_in: bool = Field(description="Without a login the office gives no access")
    office: Office
    kind: HoldingKind
    status: str
    since: date | None
    until: date | None
    reason: str
    end_reason: str | None
    proposed_by_me: bool


class CommitteeRecords(ApiModel):
    terms: list[TermView]
    holdings: list[HoldingView]
