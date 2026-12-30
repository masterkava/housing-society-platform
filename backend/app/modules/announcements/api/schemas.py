import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import AwareDatetime, Field, StringConstraints

from app.core.fields import Day, Reason, Version
from app.core.http import ApiModel
from app.modules.announcements.domain.meetings import MeetingKind
from app.modules.announcements.domain.notices import Audience, Group, NoticeKind, NoticeStatus

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=120)]
Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=5000)]


class AudienceInput(ApiModel):
    """The union of the groups. Without a building or flat, the whole society is meant."""

    groups: Annotated[list[Group], Field(max_length=len(Group))]
    node_ids: list[uuid.UUID] = Field(default=[], max_length=200)
    unit_ids: list[uuid.UUID] = Field(default=[], max_length=500)

    def parsed(self) -> Audience:
        return Audience(frozenset(self.groups), frozenset(self.node_ids), frozenset(self.unit_ids))


class CountView(ApiModel):
    with_login: Annotated[int, Field(ge=0)]
    without_login: Annotated[int, Field(ge=0)]


class MeetingInput(ApiModel):
    kind: MeetingKind
    on: Day


class MeetingView(ApiModel):
    kind: MeetingKind
    on: date
    days_needed: Annotated[
        int | None, Field(description="Clear days. Empty if no rule is known for this meeting")
    ]
    send_by: Annotated[date | None, Field(description="The last day that is still in time")]
    days_given: Annotated[
        int, Field(description="Clear days from the day it was, will be or could be sent")
    ]
    too_late: bool


class NoticeInput(ApiModel):
    kind: NoticeKind
    title: Title
    body: Body
    audience: AudienceInput
    show_until: Day
    urgent: bool = False
    meeting: Annotated[
        MeetingInput | None, Field(description="Needed for a meeting, and only for that")
    ] = None


class NoticeUpdate(NoticeInput):
    version: Version


class PublishInput(ApiModel):
    version: Version
    send_at: AwareDatetime | None = None
    accept_short_notice: Annotated[
        bool,
        Field(description="Send it although it leaves too few days before the general meeting"),
    ] = False


class EmergencyInput(ApiModel):
    title: Title
    body: Body
    audience: AudienceInput
    confirmed: Annotated[CountView, Field(description="The numbers that the sender agreed to")]


class ReasonInput(ApiModel):
    reason: Reason


class ReachView(ApiModel):
    told: int
    read: int
    alerts_sent: int
    alerts_waiting: int
    alerts_failed: int
    # Meant, but without a login. Somebody has to tell them another way.
    without_app: int


class PlaceView(ApiModel):
    id: uuid.UUID
    label: str


class NoticeView(ApiModel):
    id: uuid.UUID
    version: int
    kind: NoticeKind
    status: NoticeStatus
    title: str
    body: str
    urgent: bool
    groups: list[Group]
    node_ids: list[uuid.UUID]
    units: list[PlaceView]
    show_until: date
    written_by: str | None
    written_by_me: bool
    updated_at: datetime
    reject_reason: str | None
    published_by: str | None
    send_at: datetime | None
    sent_at: datetime | None
    withdrawn_at: datetime | None
    withdraw_reason: str | None
    meeting: MeetingView | None
    reach: ReachView


class NoticeList(ApiModel):
    items: list[NoticeView]
    next_cursor: str | None


class RecipientView(ApiModel):
    id: uuid.UUID
    name: str
    flats: str | None
    has_login: bool
    read_at: datetime | None
    # What became of the alert on the phone. Empty if they turned alerts off.
    alert: str | None


class RecipientList(ApiModel):
    items: list[RecipientView]
    next_cursor: str | None


class MyNoticeView(ApiModel):
    id: uuid.UUID
    kind: NoticeKind
    title: str
    body: str
    sent_at: datetime
    show_until: date
    current: bool
    unread: bool


class MyNoticeList(ApiModel):
    items: list[MyNoticeView]
    next_cursor: str | None
