import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import Field

from app.core.fields import Reason
from app.core.http import ApiModel
from app.modules.people.public import ConsentDecision, ConsentPurpose
from app.modules.privacy.domain.retention import LEAST_DAYS, MOST_DAYS, OldKind

Days = Annotated[int, Field(ge=LEAST_DAYS, le=MOST_DAYS)]


class DeletedAfter(ApiModel):
    kind: OldKind
    days: int


class PrivacyNoticeView(ApiModel):
    version: int
    seen_at: datetime | None = Field(description="When you confirmed this version")
    deleted_after: list[DeletedAfter] = Field(description="What is not listed is not deleted")


class NoticeSeenInput(ApiModel):
    version: Annotated[int, Field(ge=1)]


class ConsentView(ApiModel):
    id: uuid.UUID
    name: str | None
    purpose: ConsentPurpose
    decision: ConsentDecision
    wording_version: int = Field(description="Which words the person saw")
    at: datetime


class ConsentPage(ApiModel):
    items: list[ConsentView]
    next_cursor: str | None
    notice_version: int
    people: int = Field(description="Those who use the app now")
    informed: int = Field(description="How many of them confirmed the present notice")


class ActiveRuleView(ApiModel):
    id: uuid.UUID
    days: int
    advice: str
    proposed_by: str | None
    decided_by: str | None
    decided_at: datetime | None
    next_round_at: datetime | None
    last_round_at: datetime | None


class ProposedRuleView(ApiModel):
    id: uuid.UUID
    days: int
    advice: str
    proposed_by: str | None
    proposed_by_me: bool
    proposed_at: datetime


class DeletionKindView(ApiModel):
    kind: OldKind
    suggested_days: int
    active: ActiveRuleView | None = Field(description="Without it nothing is deleted")
    proposed: ProposedRuleView | None
    counted_days: int = Field(description="The proposed, else the active or suggested period")
    older: int = Field(description="Records that are older than this today")


class DeletionRulesView(ApiModel):
    least_days: int
    most_days: int
    items: list[DeletionKindView]


class DeletionRuleInput(ApiModel):
    kind: OldKind
    days: Days
    advice: Reason = Field(description="Who confirmed the period, and when")


class ReasonInput(ApiModel):
    reason: Reason


class DeletionRunView(ApiModel):
    id: uuid.UUID
    kind: OldKind
    on_day: date
    older_than: datetime
    removed: int


class DeletionRunPage(ApiModel):
    items: list[DeletionRunView]
    next_cursor: str | None
