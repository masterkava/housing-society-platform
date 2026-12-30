"""A few invented notices for one local society. The worker sends them, as it would any other."""

import uuid
from dataclasses import replace
from datetime import timedelta

from sqlalchemy import select

from app.core.clock import Clock
from app.core.context import Actor, SocietyContext
from app.core.database import Database
from app.entrypoints.composition import build_access
from app.modules.announcements.application.notices import (
    Meeting,
    NoticeDetails,
    publish_notice,
    submit_notice,
    write_notice,
)
from app.modules.announcements.domain.meetings import MeetingKind
from app.modules.announcements.domain.notices import Audience, Group, NoticeKind
from app.modules.announcements.infrastructure.tables import Notice
from app.shared.dates import india_date

EVERYONE = Audience(frozenset({Group.EVERYONE}))
OWNERS = Audience(frozenset({Group.OWNERS}))

PUBLISHED = (
    (
        NoticeKind.GENERAL,
        "Painting of the outside walls",
        "The painters begin with the east side and need about three weeks.\n\n"
        "Please take plants and clothes off the balconies, and keep the windows shut while they "
        "work on your side.",
        EVERYONE,
        30,
    ),
    (
        NoticeKind.MEETING,
        "General meeting on the repair fund",
        "The meeting is in the community hall at 10:30. It decides on the repair of the terrace "
        "and on what each flat pays for it.\n\nThe papers are with the office.",
        OWNERS,
        21,
    ),
    (
        NoticeKind.SERVICE,
        "No water tomorrow from 10:00 to 14:00",
        "The overhead tank is cleaned. Please store what you need before 10:00.",
        EVERYONE,
        2,
    ),
)


def put_up_example_notices(
    society_side: Database,
    clock: Clock,
    society_id: uuid.UUID,
    *,
    writer: uuid.UUID,
    publisher: uuid.UUID,
) -> None:
    """Does nothing if there are notices already."""
    access, today = build_access(clock), india_date(clock.now())

    def details(
        kind: NoticeKind, title: str, body: str, audience: Audience, days: int
    ) -> NoticeDetails:
        last = today + timedelta(days=days)
        meeting = Meeting(MeetingKind.SPECIAL, last) if kind is NoticeKind.MEETING else None
        return NoticeDetails(kind, title, body, audience, last, meeting=meeting)

    def as_(user_id: uuid.UUID) -> SocietyContext:
        return SocietyContext(society_id, Actor(user_id, uuid.uuid7()), "local-seed")

    with society_side.society_transaction(as_(publisher), access) as uow:
        if uow.session.scalar(select(Notice.id).where(Notice.society_id == society_id).limit(1)):
            return
        for one in PUBLISHED:
            row = write_notice(uow, clock, details(*one))
            publish_notice(uow, clock, row.id, row.version)
    with society_side.society_transaction(as_(writer), access) as uow:
        body = (
            "Accounts of the year, the auditor for the next one, and the election of the committee."
        )
        soon = details(NoticeKind.MEETING, "Annual general meeting", body, OWNERS, 9)
        write_notice(
            uow, clock, replace(soon, meeting=Meeting(MeetingKind.ANNUAL, soon.show_until))
        )
        body = "Children up to 12 play from 16:00. Parents bring a snack to share."
        waiting = details(NoticeKind.EVENT, "Children's sports day", body, EVERYONE, 14)
        submit_notice(uow, clock, write_notice(uow, clock, waiting).id)
