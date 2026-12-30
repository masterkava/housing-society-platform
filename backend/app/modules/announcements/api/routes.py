"""Notices: written and sent by the office, read by the people they are meant for."""

import uuid
from collections.abc import Sequence
from typing import Annotated

from fastapi import Depends, Query

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.fields import Cursor, Limit
from app.core.http import (
    ClockDep,
    IdempotentCommand,
    in_society,
    problem_responses,
    society_router,
)
from app.modules.access.public import names_of
from app.modules.announcements.api.schemas import (
    AudienceInput,
    CountView,
    EmergencyInput,
    MeetingInput,
    MeetingView,
    MyNoticeList,
    MyNoticeView,
    NoticeInput,
    NoticeList,
    NoticeUpdate,
    NoticeView,
    PlaceView,
    PublishInput,
    ReachView,
    ReasonInput,
    RecipientList,
    RecipientView,
)
from app.modules.announcements.application import notices, reading
from app.modules.announcements.application.audience import from_stored
from app.modules.announcements.application.notices import (
    MANAGE,
    PUBLISH,
    READ,
    SEND_EMERGENCY,
    WITHDRAW,
    Count,
    Meeting,
    NoticeDetails,
)
from app.modules.announcements.infrastructure.tables import Notice
from app.modules.society.public import known_units

router = society_router("announcements")
CONFLICT = problem_responses(409)

Reads = Annotated[SocietyUnitOfWork, in_society(READ)]
Manages = Annotated[SocietyUnitOfWork, in_society(MANAGE)]
Publishes = Annotated[SocietyUnitOfWork, in_society(PUBLISH)]
Withdraws = Annotated[SocietyUnitOfWork, in_society(WITHDRAW)]
SendsEmergency = Annotated[SocietyUnitOfWork, in_society(SEND_EMERGENCY)]
ReadsOwn = Annotated[SocietyUnitOfWork, in_society(reading.READ_OWN)]


def _views(
    uow: SocietyUnitOfWork, clock: Clock, found: Sequence[reading.Shown]
) -> list[NoticeView]:
    names = names_of(
        uow, {who for one in found for who in (one.notice.created_by, one.notice.published_by)}
    )
    audiences = {one.notice.id: from_stored(one.notice.audience) for one in found}
    units = known_units(uow, {unit for one in audiences.values() for unit in one.unit_ids})
    rules = notices.MeetingRules(uow, clock)
    computed = {
        "groups", "node_ids", "units", "written_by", "written_by_me", "published_by", "reach",
        "meeting",
    }  # fmt: skip

    def view(one: reading.Shown) -> NoticeView:
        row, audience = one.notice, audiences[one.notice.id]
        meeting = rules.of(row)
        chosen = sorted((units[unit] for unit in audience.unit_ids), key=lambda u: u.sort_key)
        return NoticeView(
            **{name: getattr(row, name) for name in NoticeView.model_fields.keys() - computed},
            groups=sorted(audience.groups),
            node_ids=sorted(audience.node_ids),
            units=[PlaceView(id=unit.id, label=unit.label) for unit in chosen],
            written_by=names.get(row.created_by) if row.created_by else None,
            written_by_me=row.created_by == uow.context.actor.user_id,
            published_by=names.get(row.published_by) if row.published_by else None,
            meeting=MeetingView.model_validate(meeting) if meeting else None,
            reach=ReachView(
                told=one.reach.told,
                read=one.reach.read,
                alerts_sent=one.reach.alerts_sent,
                alerts_waiting=one.reach.alerts_waiting,
                alerts_failed=one.reach.alerts_failed,
                without_app=one.without_app,
            ),
        )

    return [view(one) for one in found]


def _view(uow: SocietyUnitOfWork, clock: Clock, row: Notice) -> NoticeView:
    return _views(uow, clock, [reading.with_reach(uow, row)])[0]


def _details(body: NoticeInput) -> NoticeDetails:
    return NoticeDetails(
        kind=body.kind,
        title=body.title,
        body=body.body,
        audience=body.audience.parsed(),
        show_until=body.show_until,
        urgent=body.urgent,
        meeting=Meeting(body.meeting.kind, body.meeting.on) if body.meeting else None,
    )


# For the office


@router.get(
    "/notices", operation_id="listNotices", summary="Notices that were sent, or those still open"
)
def get_notices(
    uow: Reads,
    clock: ClockDep,
    show: Annotated[reading.NoticeShow, Query()] = "sent",
    cursor: Cursor = None,
    limit: Limit = 25,
) -> NoticeList:
    page = reading.list_notices(uow, show=show, cursor=cursor, limit=limit)
    return NoticeList(items=_views(uow, clock, page.items), next_cursor=page.next_cursor)


@router.post(
    "/notices", status_code=201, operation_id="createNotice", summary="Write a draft of a notice"
)
def post_notice(uow: Manages, clock: ClockDep, body: NoticeInput) -> NoticeView:
    return _view(uow, clock, notices.write_notice(uow, clock, _details(body)))


@router.post(
    "/notice-audiences",
    operation_id="countNoticeAudience",
    summary="How many people a notice would reach now. Changes nothing",
)
def post_audience(uow: Reads, clock: ClockDep, body: AudienceInput) -> CountView:
    return CountView.model_validate(notices.count_audience(uow, clock, body.parsed()))


@router.post(
    "/meeting-notice-checks",
    operation_id="checkMeetingNotice",
    summary="How many days a notice sent today would leave before the meeting. Changes nothing",
)
def post_meeting_check(uow: Reads, clock: ClockDep, body: MeetingInput) -> MeetingView:
    return MeetingView.model_validate(
        notices.preview_meeting(uow, clock, Meeting(body.kind, body.on))
    )


@router.post(
    "/emergency-notices",
    status_code=201,
    operation_id="sendEmergencyNotice",
    summary="Tell people about an emergency at once, on every phone and at any hour",
    responses=CONFLICT,
)
def post_emergency(
    uow: SendsEmergency,
    clock: ClockDep,
    command: Annotated[IdempotentCommand, Depends()],
    body: EmergencyInput,
) -> NoticeView:
    return command.run(
        uow,
        SEND_EMERGENCY,
        body,
        NoticeView,
        lambda: _view(
            uow,
            clock,
            notices.send_emergency(
                uow,
                clock,
                title=body.title,
                body=body.body,
                audience=body.audience.parsed(),
                confirmed=Count(**body.confirmed.model_dump()),
            ),
        ),
    )


@router.get("/notices/{notice_id}", operation_id="getNotice", summary="One notice and its reach")
def get_notice(uow: Reads, clock: ClockDep, notice_id: uuid.UUID) -> NoticeView:
    return _views(uow, clock, [reading.read_notice(uow, notice_id)])[0]


@router.put(
    "/notices/{notice_id}",
    operation_id="updateNotice",
    summary="Change a draft",
    responses=CONFLICT,
)
def put_notice(
    uow: Manages, clock: ClockDep, notice_id: uuid.UUID, body: NoticeUpdate
) -> NoticeView:
    return _view(
        uow, clock, notices.change_notice(uow, clock, notice_id, body.version, _details(body))
    )


@router.get(
    "/notices/{notice_id}/recipients",
    operation_id="listNoticeRecipients",
    summary="Who got it, who read it, and who has to be told another way",
)
def get_recipients(
    uow: Reads,
    notice_id: uuid.UUID,
    show: Annotated[reading.RecipientShow, Query()] = "all",
    cursor: Cursor = None,
    limit: Limit = 50,
) -> RecipientList:
    page = reading.list_recipients(uow, notice_id, show=show, cursor=cursor, limit=limit)
    return RecipientList(
        items=[
            RecipientView(
                id=one.id,
                name=one.name,
                flats=one.flats,
                has_login=one.reached is not None,
                read_at=one.reached.read_at if one.reached else None,
                alert=one.reached.alert if one.reached else None,
            )
            for one in page.items
        ],
        next_cursor=page.next_cursor,
    )


@router.post(
    "/notices/{notice_id}/submit",
    operation_id="submitNotice",
    summary="Ask the secretary or the chairman to publish it",
    responses=CONFLICT,
)
def post_submit(uow: Manages, clock: ClockDep, notice_id: uuid.UUID) -> NoticeView:
    return _view(uow, clock, notices.submit_notice(uow, clock, notice_id))


@router.post(
    "/notices/{notice_id}/discard",
    status_code=204,
    operation_id="discardNotice",
    summary="Drop a notice that was not published",
    responses=CONFLICT,
)
def post_discard(uow: Manages, clock: ClockDep, notice_id: uuid.UUID) -> None:
    notices.discard_notice(uow, clock, notice_id)


@router.post(
    "/notices/{notice_id}/return",
    operation_id="returnNotice",
    summary="Send it back to whoever wrote it",
    responses=CONFLICT,
)
def post_return(
    uow: Publishes, clock: ClockDep, notice_id: uuid.UUID, body: ReasonInput
) -> NoticeView:
    return _view(uow, clock, notices.return_notice(uow, clock, notice_id, body.reason))


@router.post(
    "/notices/{notice_id}/publish",
    operation_id="publishNotice",
    summary="Send it now, or at a later moment",
    responses=CONFLICT,
)
def post_publish(
    uow: Publishes, clock: ClockDep, notice_id: uuid.UUID, body: PublishInput
) -> NoticeView:
    return _view(
        uow,
        clock,
        notices.publish_notice(
            uow,
            clock,
            notice_id,
            body.version,
            body.send_at,
            accept_short_notice=body.accept_short_notice,
        ),
    )


@router.post(
    "/notices/{notice_id}/withdraw",
    operation_id="withdrawNotice",
    summary="Take back a notice that was published. Members no longer see it",
    responses=CONFLICT,
)
def post_withdraw(
    uow: Withdraws, clock: ClockDep, notice_id: uuid.UUID, body: ReasonInput
) -> NoticeView:
    return _view(uow, clock, notices.withdraw_notice(uow, clock, notice_id, body.reason))


# For the people it is meant for


def _own(one: reading.OwnNotice) -> MyNoticeView:
    row = one.notice
    return MyNoticeView.model_validate(
        {
            **{name: getattr(row, name) for name in ("id", "kind", "title", "body", "sent_at")},
            "show_until": row.show_until,
            "current": one.current,
            "unread": one.unread,
        }
    )


@router.get(
    "/my-notices", operation_id="listMyNotices", summary="Notices for oneself, the latest first"
)
def get_my_notices(
    uow: ReadsOwn, clock: ClockDep, cursor: Cursor = None, limit: Limit = 25
) -> MyNoticeList:
    page = reading.my_notices(uow, clock, cursor=cursor, limit=limit)
    return MyNoticeList(items=[_own(one) for one in page.items], next_cursor=page.next_cursor)


@router.get("/my-notices/{notice_id}", operation_id="getMyNotice", summary="One notice for oneself")
def get_my_notice(uow: ReadsOwn, clock: ClockDep, notice_id: uuid.UUID) -> MyNoticeView:
    return _own(reading.my_notice(uow, clock, notice_id))


@router.post(
    "/my-notices/{notice_id}/read",
    status_code=204,
    operation_id="readMyNotice",
    summary="Say that one has read it",
)
def post_my_read(uow: ReadsOwn, clock: ClockDep, notice_id: uuid.UUID) -> None:
    reading.open_my_notice(uow, clock, notice_id)
