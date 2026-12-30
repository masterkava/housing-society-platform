"""Notices from the first draft to the last withdrawal (IMPLEMENTATION_ROADMAP.md, phase 1E)."""

import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import cached_property

from sqlalchemy import insert

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid
from app.core.events import EventPayload, Queue, Received, SocietyEvent, publish
from app.core.logging import get_logger
from app.core.records import apply, created, get_row, touch
from app.modules.announcements.application.audience import (
    Meant,
    Registers,
    as_stored,
    check,
    from_stored,
)
from app.modules.announcements.domain.meetings import MeetingCheck, MeetingKind, check_meeting
from app.modules.announcements.domain.notices import (
    TEMPLATE_OF,
    Audience,
    NoticeKind,
    NoticeStatus,
)
from app.modules.announcements.infrastructure.tables import Notice, Recipient
from app.modules.audit.public import Change, record_audit
from app.modules.notifications.public import NewMessage, tell_members, withdraw_messages
from app.modules.society.public import current_jurisdiction
from app.shared.dates import india_date
from app.shared.identifiers import new_id

log = get_logger(__name__)

READ = "announcements.notice.read"
MANAGE = "announcements.notice.manage"
PUBLISH = "announcements.notice.publish"
WITHDRAW = "announcements.notice.withdraw"
SEND_EMERGENCY = "announcements.emergency.send"

# What a notification is about. The apps open the notice.
SOURCE = "announcements.notice"
SUMMARY = 160
LONGEST = timedelta(days=366)
MOST_AHEAD = timedelta(days=90)


class NoticeDue(EventPayload):
    notice_id: uuid.UUID


NOTICE_DUE = SocietyEvent("announcements.notice_due.v1", NoticeDue, Queue.BULK)


class NoticeNotOpen(Conflict):
    code = "announcements.notice_not_open"
    title = "This notice is no longer in a state that allows this"


class AudienceChanged(Conflict):
    code = "announcements.audience_changed"
    title = "The number of people has changed. Check it again"


class NobodyMeant(Conflict):
    code = "announcements.nobody_meant"
    title = "Nobody in the registers belongs to this group"


class NoticeTooLate(Conflict):
    code = "announcements.meeting_notice_too_late"
    title = (
        "The notice leaves fewer days than the rules ask for. Agree to that, or move the meeting"
    )


@dataclass(frozen=True)
class Meeting:
    kind: MeetingKind
    on: date


@dataclass(frozen=True)
class NoticeDetails:
    kind: NoticeKind
    title: str
    body: str
    audience: Audience
    show_until: date
    urgent: bool = False
    meeting: Meeting | None = None


@dataclass(frozen=True)
class Count:
    """How many people a notice would reach now."""

    with_login: int
    without_login: int


# Writing


def count_audience(uow: SocietyUnitOfWork, clock: Clock, audience: Audience) -> Count:
    uow.authorise(READ)
    check(uow, audience)
    return _count(Registers(uow, clock).meant(audience))


def _count(meant: Meant) -> Count:
    return Count(len(meant.with_login), len(meant.without))


def write_notice(uow: SocietyUnitOfWork, clock: Clock, new: NoticeDetails) -> Notice:
    uow.authorise(MANAGE)
    row = Notice(**created(uow, clock), **_checked(uow, clock, new), status=NoticeStatus.DRAFT)
    uow.session.add(row)
    uow.session.flush()
    return row


def change_notice(
    uow: SocietyUnitOfWork, clock: Clock, notice_id: uuid.UUID, based_on: int, new: NoticeDetails
) -> Notice:
    """Only a draft. Whoever wants to change a submitted notice sends it back first."""
    uow.authorise(MANAGE)
    row = _in_state(uow, notice_id, {NoticeStatus.DRAFT, NoticeStatus.FAILED})
    touch(uow, clock, row, based_on)
    apply(row, _checked(uow, clock, new))
    return row


def _checked(uow: SocietyUnitOfWork, clock: Clock, new: NoticeDetails) -> dict[str, object]:
    if new.kind is NoticeKind.EMERGENCY:
        raise Invalid(fields=[FieldError("body.kind", "emergency_apart", "Send it at once")])
    if new.urgent and new.kind is not NoticeKind.SERVICE:
        raise Invalid(fields=[FieldError("body.urgent", "not_urgent", "Only for a service")])
    if (new.meeting is None) != (new.kind is not NoticeKind.MEETING):
        raise Invalid(
            fields=[FieldError("body.meeting", "needs_meeting", "Say which meeting, and when")]
        )
    if new.meeting is not None and new.meeting.on < india_date(clock.now()):
        raise Invalid(fields=[FieldError("body.meeting.on", "in_the_past", "Choose a later day")])
    check(uow, new.audience)
    _check_last_day(clock, new.show_until)
    return {
        "kind": new.kind,
        "title": new.title,
        "body": new.body,
        "urgent": new.urgent,
        "audience": as_stored(new.audience),
        "show_until": new.show_until,
        "meeting_kind": new.meeting.kind if new.meeting else None,
        "meeting_on": new.meeting.on if new.meeting else None,
    }


def _check_last_day(clock: Clock, day: date) -> None:
    today = india_date(clock.now())
    if day < today:
        raise Invalid(fields=[FieldError("body.show_until", "in_the_past", "Choose a later day")])
    if day > today + LONGEST:
        raise Invalid(
            fields=[FieldError("body.show_until", "too_far_ahead", "Choose an earlier day")]
        )


# The days that a notice of a meeting leaves


class MeetingRules:
    """What the law of the society asks for. It is read once, when it is needed."""

    def __init__(self, uow: SocietyUnitOfWork, clock: Clock) -> None:
        self._uow = uow
        self._today = india_date(clock.now())

    @cached_property
    def _needed(self) -> dict[MeetingKind, int | None]:
        law = current_jurisdiction(self._uow)
        return {
            MeetingKind.ANNUAL: law.annual_meeting_notice_days,
            MeetingKind.SPECIAL: law.special_meeting_notice_days,
            MeetingKind.REDEVELOPMENT: law.redevelopment_meeting_notice_days,
            MeetingKind.OTHER: None,
        }

    def check(self, meeting: Meeting, sent_on: date | None = None) -> MeetingCheck:
        """Without a day, as if the notice went out today."""
        needed = self._needed[meeting.kind]
        return check_meeting(meeting.kind, meeting.on, sent_on or self._today, needed)

    def of(self, row: Notice) -> MeetingCheck | None:
        """Counted from the day on which it was sent, will be sent, or could be sent now."""
        if row.meeting_kind is None or row.meeting_on is None:
            return None
        moment = row.sent_at or (row.send_at if row.status == NoticeStatus.SCHEDULED else None)
        meeting = Meeting(MeetingKind(row.meeting_kind), row.meeting_on)
        return self.check(meeting, india_date(moment) if moment else None)


def preview_meeting(uow: SocietyUnitOfWork, clock: Clock, meeting: Meeting) -> MeetingCheck:
    uow.authorise(READ)
    return MeetingRules(uow, clock).check(meeting)


def _in_state(
    uow: SocietyUnitOfWork, notice_id: uuid.UUID, states: Collection[NoticeStatus]
) -> Notice:
    row = get_row(uow, Notice, notice_id, lock=True)
    if row.status not in states:
        raise NoticeNotOpen
    return row


def submit_notice(uow: SocietyUnitOfWork, clock: Clock, notice_id: uuid.UUID) -> Notice:
    uow.authorise(MANAGE)
    row = _in_state(uow, notice_id, {NoticeStatus.DRAFT})
    touch(uow, clock, row, row.version)
    row.status = NoticeStatus.SUBMITTED
    row.submitted_at, row.submitted_by = clock.now(), uow.context.actor.user_id
    row.reject_reason = None
    _audit(uow, clock, "submitted", row)
    return row


def discard_notice(uow: SocietyUnitOfWork, clock: Clock, notice_id: uuid.UUID) -> None:
    uow.authorise(MANAGE)
    open_states = {NoticeStatus.DRAFT, NoticeStatus.SUBMITTED, NoticeStatus.FAILED}
    row = _in_state(uow, notice_id, open_states)
    touch(uow, clock, row, row.version)
    row.status = NoticeStatus.DISCARDED
    _audit(uow, clock, "discarded", row)


# Deciding


def return_notice(
    uow: SocietyUnitOfWork, clock: Clock, notice_id: uuid.UUID, reason: str
) -> Notice:
    """Back to whoever wrote it."""
    uow.authorise(PUBLISH)
    row = _in_state(uow, notice_id, {NoticeStatus.SUBMITTED})
    touch(uow, clock, row, row.version)
    row.status, row.reject_reason = NoticeStatus.DRAFT, reason
    _audit(uow, clock, "returned", row, reason)
    return row


def publish_notice(
    uow: SocietyUnitOfWork,
    clock: Clock,
    notice_id: uuid.UUID,
    based_on: int,
    send_at: datetime | None = None,
    *,
    accept_short_notice: bool = False,
) -> Notice:
    """The version makes sure that the text is the one that was read. Too few days before a general
    meeting do not stop the notice, but somebody has to agree to it by name (PO-02)."""
    uow.authorise(PUBLISH)
    row = _in_state(
        uow, notice_id, {NoticeStatus.DRAFT, NoticeStatus.SUBMITTED, NoticeStatus.FAILED}
    )
    touch(uow, clock, row, based_on)
    now = clock.now()
    when = max(send_at or now, now)
    if when > now + MOST_AHEAD:
        raise Invalid(fields=[FieldError("body.send_at", "too_far_ahead", "Choose an earlier day")])
    if india_date(when) > row.show_until:
        raise Invalid(
            fields=[FieldError("body.send_at", "after_last_day", "Choose an earlier day")]
        )
    audience = from_stored(row.audience)
    check(uow, audience)
    if _count(Registers(uow, clock).meant(audience)) == Count(0, 0):
        raise NobodyMeant
    row.status = NoticeStatus.SCHEDULED
    row.published_at, row.published_by, row.send_at = now, uow.context.actor.user_id, when
    meeting = MeetingRules(uow, clock).of(row)
    if meeting is not None and meeting.on < india_date(when):
        raise Invalid(
            fields=[FieldError("body.send_at", "after_meeting", "The meeting is over by then")]
        )
    short = meeting if meeting is not None and meeting.too_late else None
    if short is not None and not accept_short_notice:
        raise NoticeTooLate
    publish(uow, NOTICE_DUE, NoticeDue(notice_id=row.id), clock, not_before=when)
    _audit(uow, clock, "published", row, short=short)
    return row


def send_emergency(
    uow: SocietyUnitOfWork,
    clock: Clock,
    *,
    title: str,
    body: str,
    audience: Audience,
    confirmed: Count,
) -> Notice:
    """At once, without a second person and also while the society is suspended.

    `confirmed` is the number of people that the sender saw and agreed to.
    """
    uow.authorise(SEND_EMERGENCY)
    check(uow, audience)
    registers = Registers(uow, clock)
    meant = registers.meant(audience)
    if _count(meant) != confirmed:
        raise AudienceChanged
    if not meant.with_login:
        raise NobodyMeant
    now, actor = clock.now(), uow.context.actor.user_id
    row = Notice(
        **created(uow, clock),
        kind=NoticeKind.EMERGENCY,
        title=title,
        body=body,
        urgent=True,
        audience=as_stored(audience),
        # An emergency is over soon. It stays in the list of earlier notices.
        show_until=india_date(now) + timedelta(days=1),
        status=NoticeStatus.SCHEDULED,
        published_at=now,
        published_by=actor,
        send_at=now,
    )
    uow.session.add(row)
    uow.session.flush()
    _send(uow, clock, row, registers, meant)
    _audit(uow, clock, "emergency_sent", row)
    return row


def withdraw_notice(
    uow: SocietyUnitOfWork, clock: Clock, notice_id: uuid.UUID, reason: str
) -> Notice:
    """Members no longer see it. The office keeps it, with who got it and who had read it."""
    uow.authorise(WITHDRAW)
    row = _in_state(uow, notice_id, {NoticeStatus.SCHEDULED, NoticeStatus.SENT})
    touch(uow, clock, row, row.version)
    row.status, row.withdraw_reason = NoticeStatus.WITHDRAWN, reason
    row.withdrawn_at, row.withdrawn_by = clock.now(), uow.context.actor.user_id
    uow.session.flush()
    withdraw_messages(uow, clock, SOURCE, row.id)
    _audit(uow, clock, "withdrawn", row, reason)
    return row


# Sending


class NoticeSender:
    """Consumes `announcements.notice_due.v1`."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock

    def handle(self, uow: SocietyUnitOfWork, event: Received[NoticeDue]) -> None:
        row = _find(uow, event.payload.notice_id)
        # Withdrawn in the meantime, or sent because of an earlier event.
        if row.status != NoticeStatus.SCHEDULED:
            return
        # The society may have been suspended since, or the person may have left their office.
        if not uow.may(PUBLISH):
            row.status = NoticeStatus.FAILED
            log.warning("notice_not_allowed_any_more", notice_id=row.id)
            return
        registers = Registers(uow, self._clock)
        meant = registers.meant(from_stored(row.audience))
        _send(uow, self._clock, row, registers, meant)

    def give_up(self, uow: SocietyUnitOfWork, event: Received[NoticeDue]) -> None:
        row = _find(uow, event.payload.notice_id)
        if row.status == NoticeStatus.SCHEDULED:
            row.status = NoticeStatus.FAILED


def _find(uow: SocietyUnitOfWork, notice_id: uuid.UUID) -> Notice:
    return get_row(uow, Notice, notice_id, lock=True)


def _send(
    uow: SocietyUnitOfWork, clock: Clock, row: Notice, registers: Registers, meant: Meant
) -> None:
    units = registers.units
    place_of = {
        unit_id: place
        for place, unit_id in enumerate(sorted(units, key=lambda one: units[one].sort_key))
    }

    def recipient(
        flats: set[uuid.UUID], user_id: uuid.UUID | None, party_id: uuid.UUID | None
    ) -> tuple[int, dict[str, object]]:
        known = sorted(flats & place_of.keys(), key=place_of.__getitem__)
        labels = ", ".join(units[one].label for one in known) or None
        first = place_of[known[0]] if known else len(place_of)
        return first, {"user_account_id": user_id, "party_id": party_id, "flats": labels}

    found = [recipient(flats, user_id, None) for user_id, flats in meant.with_login.items()]
    found += [recipient(flats, None, party_id) for party_id, flats in meant.without.items()]
    # In the order of the flats, which is then the order of the ids and of the list on screen.
    found.sort(key=lambda one: one[0])
    if found:
        uow.session.execute(
            insert(Recipient),
            [
                {"id": new_id(), "society_id": uow.society_id, "notice_id": row.id, **values}
                for _, values in found
            ],
        )
    row.status, row.sent_at = NoticeStatus.SENT, clock.now()
    uow.session.flush()
    tell_members(
        uow,
        clock,
        NewMessage(
            template=TEMPLATE_OF[NoticeKind(row.kind)],
            values={"title": row.title, "summary": _summary(row.body)},
            source_type=SOURCE,
            source_id=row.id,
            urgent=row.urgent,
        ),
        meant.with_login,
    )
    log.info(
        "notice_sent",
        notice_id=row.id,
        with_login=len(meant.with_login),
        without_login=len(meant.without),
    )


def _summary(body: str) -> str:
    line = " ".join(body.split())
    return line if len(line) <= SUMMARY else f"{line[: SUMMARY - 1].rstrip()}…"


def _audit(
    uow: SocietyUnitOfWork,
    clock: Clock,
    what: str,
    row: Notice,
    reason: str | None = None,
    short: MeetingCheck | None = None,
) -> None:
    record_audit(
        uow,
        clock,
        action=f"announcements.notice.{what}",
        object_type="announcements.notice",
        object_id=row.id,
        changes=(
            {"clear_days": Change(str(short.days_needed), str(short.days_given))} if short else None
        ),
        reason=reason,
    )
