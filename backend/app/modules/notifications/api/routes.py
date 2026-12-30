"""What a society told the signed-in person, and which alerts they want on their phone."""

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import Field

from app.core.database import SocietyUnitOfWork
from app.core.fields import Cursor, Limit
from app.core.http import ApiModel, ClockDep, in_society, society_router
from app.modules.notifications.application import inbox
from app.modules.notifications.application.inbox import READ_INBOX, UPDATE_INBOX
from app.modules.notifications.domain.templates import Category

router = society_router("notifications")

Reads = Annotated[SocietyUnitOfWork, in_society(READ_INBOX)]
Updates = Annotated[SocietyUnitOfWork, in_society(UPDATE_INBOX)]


class NotificationView(ApiModel):
    id: uuid.UUID
    category: Category
    title: str
    body: str
    # What it is about, for example `announcements.notice`. A client ignores a type it cannot open.
    source_type: str
    source_id: uuid.UUID
    created_at: datetime
    read_at: datetime | None


class NotificationList(ApiModel):
    items: list[NotificationView]
    unread: int
    next_cursor: str | None


class ReadUpTo(ApiModel):
    up_to: uuid.UUID
    category: Category | None = Field(default=None, description="Only those of one kind")


class AlertChoice(ApiModel):
    category: Category
    push: bool


class AlertChoices(ApiModel):
    items: list[AlertChoice]


@router.get(
    "/my-notifications",
    operation_id="listMyNotifications",
    summary="Messages to oneself, the latest first",
)
def get_inbox(
    uow: Reads, category: Category | None = None, cursor: Cursor = None, limit: Limit = 25
) -> NotificationList:
    found = inbox.read_inbox(uow, category=category, cursor=cursor, limit=limit)
    return NotificationList(
        items=[
            NotificationView(
                id=one.delivery.id,
                category=Category(one.message.category),
                title=one.message.title,
                body=one.message.body,
                source_type=one.message.source_type,
                source_id=one.message.source_id,
                created_at=one.message.created_at,
                read_at=one.delivery.read_at,
            )
            for one in found.page.items
        ],
        unread=found.unread,
        next_cursor=found.page.next_cursor,
    )


@router.post(
    "/my-notifications/{notification_id}/read",
    status_code=204,
    operation_id="readMyNotification",
    summary="Mark one as read",
)
def post_read(uow: Updates, clock: ClockDep, notification_id: uuid.UUID) -> None:
    inbox.mark_read(uow, clock, notification_id)


@router.post(
    "/my-notifications/read",
    status_code=204,
    operation_id="readMyNotifications",
    summary="Mark all as read, up to the newest one that was on screen",
)
def post_all_read(uow: Updates, clock: ClockDep, body: ReadUpTo) -> None:
    inbox.mark_all_read(uow, clock, body.up_to, body.category)


@router.get(
    "/my-alert-choices",
    operation_id="listMyAlertChoices",
    summary="Which messages also ring on the phone. Emergencies always do",
)
def get_choices(uow: Reads) -> AlertChoices:
    return AlertChoices(items=[AlertChoice.model_validate(one) for one in inbox.read_choices(uow)])


@router.put(
    "/my-alert-choices",
    status_code=204,
    operation_id="saveMyAlertChoice",
    summary="Turn the alerts of one kind on or off",
)
def put_choice(uow: Updates, clock: ClockDep, body: AlertChoice) -> None:
    inbox.choose(uow, clock, body.category, push=body.push)
