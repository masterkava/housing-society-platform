import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import Field, StringConstraints

from app.core.fields import Day, Reason, ShortText, Version
from app.core.http import ApiModel
from app.modules.complaints.domain.complaints import (
    PHOTOS,
    Act,
    Category,
    Entry,
    Outcome,
    Place,
    Priority,
    Status,
)

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=120)]
Words = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
Photos = Annotated[
    list[uuid.UUID],
    Field(max_length=PHOTOS, description="Files that were uploaded and checked, each used once"),
]
Rating = Annotated[int, Field(ge=1, le=5)]
Hours = Annotated[int, Field(ge=1, le=24 * 90)]


class ComplaintFields(ApiModel):
    title: Title
    details: Words | None = None
    category: Category
    priority: Priority = Priority.NORMAL
    place: Place
    location: ShortText | None = None
    photos: Photos = Field(default_factory=list)


class MyComplaintInput(ComplaintFields):
    unit_id: uuid.UUID = Field(description="Your flat, also when it is about something outside it")


class ComplaintInput(ComplaintFields):
    unit_id: uuid.UUID | None = Field(None, description="The flat whose people reported it")
    node_id: uuid.UUID | None = Field(None, description="The building, if no flat is named")


class ComplaintChange(ApiModel):
    version: Version
    category: Category
    priority: Priority


class AssignInput(ApiModel):
    assignee_id: uuid.UUID = Field(description="One of `listComplaintAssignees`")
    helper: ShortText | None = Field(
        None, description="Who comes, if that is somebody without a login"
    )
    note: Words | None = None


class StartInput(ApiModel):
    note: Words | None = None


class HoldInput(ApiModel):
    reason: Reason
    until: Day


class ResolveInput(ApiModel):
    note: Words
    photos: Photos = Field(default_factory=list)


class ComplaintReason(ApiModel):
    reason: Reason


class WithdrawInput(ApiModel):
    reason: Reason | None = None


class ReopenInput(ApiModel):
    reason: Reason
    photos: Photos = Field(default_factory=list)


class ConfirmInput(ApiModel):
    rating: Rating
    note: Words | None = None


class CommentInput(ApiModel):
    text: Words
    photos: Photos = Field(default_factory=list)


class ComplaintSummary(ApiModel):
    id: uuid.UUID
    reference: str
    title: str
    category: Category
    priority: Priority
    place: Place
    location: str | None
    unit_id: uuid.UUID | None
    unit_label: str | None
    node_id: uuid.UUID | None
    building: str | None
    status: Status
    outcome: Outcome | None
    assignee: str | None
    helper: str | None
    due_at: datetime
    late: bool
    escalated_at: datetime | None
    raised_at: datetime
    unread: bool = Field(description="There is a message about it that you did not open")


class ComplaintList(ApiModel):
    items: list[ComplaintSummary]
    next_cursor: str | None


class PhotoView(ApiModel):
    id: uuid.UUID


class ComplaintEntry(ApiModel):
    id: uuid.UUID
    kind: Entry
    at: datetime
    by: str | None = Field(description="Empty when it happened because time passed")
    by_me: bool
    note: str | None
    internal: bool = Field(description="Residents do not see it")
    assignee: str | None
    helper: str | None
    until: date | None
    rating: int | None
    photos: list[PhotoView]


class ComplaintView(ComplaintSummary):
    version: int
    details: str | None
    raised_by: str | None
    by_office: bool
    assignee_id: uuid.UUID | None
    shared_with_owner: bool
    resolved_at: datetime | None
    closed_at: datetime | None
    rating: int | None
    timeline: list[ComplaintEntry]
    may: list[Act] = Field(description="What you may do with it now")


class PhotoLink(ApiModel):
    id: uuid.UUID
    url: str = Field(description="Opens the photo without a sign-in, for some minutes")


class PhotoLinks(ApiModel):
    items: list[PhotoLink]


class CategoryCount(ApiModel):
    category: Category
    count: int


class ComplaintCounts(ApiModel):
    active: int
    waiting: int = Field(description="Nobody has taken them on yet")
    late: int
    on_hold: int
    to_confirm: int = Field(description="The resident has not said yet whether it is put right")
    mine: int
    by_category: list[CategoryCount]


class AssigneeView(ApiModel):
    user_id: uuid.UUID
    name: str


class AssigneeList(ApiModel):
    items: list[AssigneeView]


class ComplaintRuleInput(ApiModel):
    category: Category
    version: Version | None = Field(description="None if the society has not decided anything yet")
    normal_hours: Hours
    urgent_hours: Hours
    assignee_id: uuid.UUID | None = None


class ComplaintRuleView(ApiModel):
    category: Category
    normal_hours: int
    urgent_hours: int
    assignee_id: uuid.UUID | None
    assignee: str | None
    assignee_left: bool = Field(description="They no longer have a role for it")
    version: int | None


class ComplaintRules(ApiModel):
    items: list[ComplaintRuleView]
