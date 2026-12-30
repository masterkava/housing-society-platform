"""Notices for the office, and for the people they are meant for."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import Select, func, or_, select, tuple_

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import FieldError, Invalid, NotFound
from app.core.paging import id_from_cursor, key_from_cursor
from app.core.records import get_row
from app.modules.access.public import names_of
from app.modules.announcements.application.audience import Registers, from_stored
from app.modules.announcements.application.notices import MANAGE, READ, SOURCE
from app.modules.announcements.domain.notices import NoticeStatus
from app.modules.announcements.infrastructure.tables import Notice, Recipient
from app.modules.notifications.public import (
    Reach,
    Reached,
    mark_source_read,
    reach_of,
    unread_sources,
    who_was_reached,
)
from app.modules.people.public import known_parties
from app.shared.dates import india_date
from app.shared.pagination import Page, encode_cursor, encode_key_cursor

READ_OWN = "announcements.own.read"

type NoticeShow = Literal["open", "sent"]
type RecipientShow = Literal["all", "unread", "without_app"]

_OPEN = (
    NoticeStatus.DRAFT,
    NoticeStatus.SUBMITTED,
    NoticeStatus.FAILED,
    NoticeStatus.SCHEDULED,
)
_SENT = (NoticeStatus.SENT, NoticeStatus.WITHDRAWN)
# Seen by those who may read notices but not write them.
_DECIDED = (NoticeStatus.SCHEDULED, NoticeStatus.FAILED, *_SENT)


@dataclass(frozen=True)
class Shown:
    notice: Notice
    reach: Reach
    # People who were meant but have no login. Somebody has to tell them another way.
    without_app: int


def _latest_first(
    uow: SocietyUnitOfWork, query: Select[Notice], cursor: str | None, limit: int
) -> Page[Notice]:
    """By the moment it was sent, or written if it was not."""
    moment = func.coalesce(Notice.sent_at, Notice.created_at)
    if cursor:
        key, last_id = key_from_cursor(cursor)
        try:
            before = datetime.fromisoformat(key)
        except ValueError as error:
            raise Invalid(
                fields=[FieldError("query.cursor", "cursor_invalid", "Unknown cursor")]
            ) from error
        query = query.where(tuple_(moment, Notice.id) < (before, last_id))
    rows = uow.session.scalars(
        query.order_by(moment.desc(), Notice.id.desc()).limit(limit + 1)
    ).all()
    page = rows[:limit]
    more = None
    if len(rows) > limit:
        last = page[-1]
        more = encode_key_cursor((last.sent_at or last.created_at).isoformat(), last.id)
    return Page(page, more)


# For the office


def list_notices(
    uow: SocietyUnitOfWork, *, show: NoticeShow = "sent", cursor: str | None = None, limit: int = 25
) -> Page[Shown]:
    uow.authorise(READ)
    states: tuple[NoticeStatus, ...] = _SENT if show == "sent" else _OPEN
    if not uow.may(MANAGE):
        states = tuple(one for one in states if one in _DECIDED)
    query = select(Notice).where(Notice.society_id == uow.society_id, Notice.status.in_(states))
    page = _latest_first(uow, query, cursor, limit)
    return Page(_with_reach(uow, page.items), page.next_cursor)


def read_notice(uow: SocietyUnitOfWork, notice_id: uuid.UUID) -> Shown:
    uow.authorise(READ)
    return with_reach(uow, _for_office(uow, notice_id))


def with_reach(uow: SocietyUnitOfWork, row: Notice) -> Shown:
    return _with_reach(uow, [row])[0]


def _for_office(uow: SocietyUnitOfWork, notice_id: uuid.UUID) -> Notice:
    row = get_row(uow, Notice, notice_id)
    if row.status not in _DECIDED and not uow.may(MANAGE):
        raise NotFound
    return row


def _with_reach(uow: SocietyUnitOfWork, rows: Sequence[Notice]) -> list[Shown]:
    ids = [row.id for row in rows]
    reach = reach_of(uow, SOURCE, ids)
    counts = uow.session.execute(
        select(Recipient.notice_id, func.count())
        .where(
            Recipient.society_id == uow.society_id,
            Recipient.notice_id.in_(ids),
            Recipient.party_id.is_not(None),
        )
        .group_by(Recipient.notice_id)
    )
    without: dict[uuid.UUID, int] = {row[0]: row[1] for row in counts}
    return [Shown(row, reach.get(row.id, Reach()), without.get(row.id, 0)) for row in rows]


@dataclass(frozen=True)
class RecipientShown:
    id: uuid.UUID
    name: str
    flats: str | None
    # None for somebody without a login.
    reached: Reached | None


def list_recipients(
    uow: SocietyUnitOfWork,
    notice_id: uuid.UUID,
    *,
    show: RecipientShow = "all",
    cursor: str | None = None,
    limit: int = 50,
) -> Page[RecipientShown]:
    """Sorted by flat, with what each of them got."""
    uow.authorise(READ)
    _for_office(uow, notice_id)
    query = select(Recipient).where(
        Recipient.society_id == uow.society_id, Recipient.notice_id == notice_id
    )
    if show == "without_app":
        query = query.where(Recipient.party_id.is_not(None))
    elif show == "unread":
        everybody = who_was_reached(uow, SOURCE, notice_id)
        unread = [user_id for user_id, one in everybody.items() if one.read_at is None]
        query = query.where(Recipient.user_account_id.in_(unread))
    if cursor:
        query = query.where(Recipient.id > id_from_cursor(cursor))
    rows = uow.session.scalars(query.order_by(Recipient.id).limit(limit + 1)).all()
    page = rows[:limit]
    users = {row.user_account_id for row in page if row.user_account_id}
    names = names_of(uow, users)
    parties = known_parties(uow, {row.party_id for row in page if row.party_id})
    reached = who_was_reached(uow, SOURCE, notice_id, users)
    items = []
    for row in page:
        if row.user_account_id:
            name, got = names[row.user_account_id], reached.get(row.user_account_id)
        elif row.party_id:
            name, got = parties[row.party_id].display_name, None
        items.append(RecipientShown(row.id, name, row.flats, got))
    return Page(items, encode_cursor(page[-1].id) if len(rows) > limit else None)


# For the person it is meant for


@dataclass(frozen=True)
class OwnNotice:
    notice: Notice
    # Its last day has not passed.
    current: bool
    unread: bool


def my_notices(
    uow: SocietyUnitOfWork, clock: Clock, *, cursor: str | None = None, limit: int = 25
) -> Page[OwnNotice]:
    """What somebody got, and what is still current and meant for them although they came later."""
    uow.authorise(READ_OWN)
    query = select(Notice).where(
        Notice.society_id == uow.society_id,
        Notice.status == NoticeStatus.SENT,
        or_(Notice.id.in_(_received(uow)), Notice.id.in_(_current_for_me(uow, clock))),
    )
    page = _latest_first(uow, query, cursor, limit)
    return Page(_own(uow, clock, page.items), page.next_cursor)


def my_notice(uow: SocietyUnitOfWork, clock: Clock, notice_id: uuid.UUID) -> OwnNotice:
    uow.authorise(READ_OWN)
    return _own(uow, clock, [_mine(uow, clock, notice_id)])[0]


def open_my_notice(uow: SocietyUnitOfWork, clock: Clock, notice_id: uuid.UUID) -> None:
    """The office sees that it was read."""
    uow.authorise(READ_OWN)
    mark_source_read(uow, clock, SOURCE, _mine(uow, clock, notice_id).id)


def _mine(uow: SocietyUnitOfWork, clock: Clock, notice_id: uuid.UUID) -> Notice:
    row = get_row(uow, Notice, notice_id)
    if row.status != NoticeStatus.SENT:
        raise NotFound
    got_it = uow.session.scalar(_received(uow).where(Recipient.notice_id == row.id))
    if not got_it and row.id not in _current_for_me(uow, clock):
        raise NotFound
    return row


def _received(uow: SocietyUnitOfWork) -> Select[uuid.UUID]:
    return select(Recipient.notice_id).where(
        Recipient.society_id == uow.society_id,
        Recipient.user_account_id == uow.context.actor.user_id,
    )


def _current_for_me(uow: SocietyUnitOfWork, clock: Clock) -> list[uuid.UUID]:
    """Those that somebody did not get, because they moved in or took an office afterwards."""
    rows = uow.session.scalars(
        select(Notice).where(
            Notice.society_id == uow.society_id,
            Notice.status == NoticeStatus.SENT,
            Notice.show_until >= india_date(clock.now()),
            Notice.id.not_in(_received(uow)),
        )
    ).all()
    registers = Registers(uow, clock)
    return [row.id for row in rows if registers.includes_me(from_stored(row.audience))]


def _own(uow: SocietyUnitOfWork, clock: Clock, rows: Sequence[Notice]) -> list[OwnNotice]:
    today, unread = india_date(clock.now()), unread_sources(uow, SOURCE)
    return [OwnNotice(row, row.show_until >= today, row.id in unread) for row in rows]
