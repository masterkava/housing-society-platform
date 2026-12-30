"""What one person sees of the messages that a society sent them."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import ColumnElement, and_, func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import FieldError, Invalid, NotFound
from app.core.paging import id_from_cursor
from app.modules.notifications.domain.templates import OPTIONAL, Category
from app.modules.notifications.infrastructure.tables import Delivery, Message, Preference
from app.shared.identifiers import new_id
from app.shared.pagination import Page, encode_cursor

READ_INBOX = "notifications.inbox.read"
UPDATE_INBOX = "notifications.inbox.update"


@dataclass(frozen=True)
class Received:
    delivery: Delivery
    message: Message


@dataclass(frozen=True)
class Inbox:
    page: Page[Received]
    unread: int


def _mine(uow: SocietyUnitOfWork) -> ColumnElement[bool]:
    return and_(
        Delivery.society_id == uow.society_id,
        Delivery.user_account_id == uow.context.actor.user_id,
        Delivery.channel == "in_app",
    )


def _shown() -> ColumnElement[bool]:
    return and_(
        Message.society_id == Delivery.society_id,
        Message.id == Delivery.message_id,
        Message.withdrawn_at.is_(None),
    )


def read_inbox(
    uow: SocietyUnitOfWork,
    *,
    category: Category | None = None,
    cursor: str | None = None,
    limit: int = 25,
) -> Inbox:
    """The latest first. With a category, everything counts only what belongs to it."""
    uow.authorise(READ_INBOX)
    wanted = _mine(uow)
    if category:
        wanted = and_(wanted, Message.category == category)
    query = select(Delivery, Message).join(Message, _shown()).where(wanted)
    if cursor:
        query = query.where(Delivery.id < id_from_cursor(cursor))
    rows = uow.session.execute(query.order_by(Delivery.id.desc()).limit(limit + 1)).all()
    items = [Received(delivery, message) for delivery, message in rows[:limit]]
    unread = uow.session.scalar(
        select(func.count())
        .select_from(Delivery)
        .join(Message, _shown())
        .where(wanted, Delivery.read_at.is_(None))
    )
    more = encode_cursor(items[-1].delivery.id) if len(rows) > limit else None
    return Inbox(Page(items, more), unread or 0)


def mark_read(uow: SocietyUnitOfWork, clock: Clock, delivery_id: uuid.UUID) -> None:
    uow.authorise(UPDATE_INBOX)
    found = uow.session.scalar(select(Delivery).where(_mine(uow), Delivery.id == delivery_id))
    if found is None:
        raise NotFound
    found.read_at = found.read_at or clock.now()


def mark_all_read(
    uow: SocietyUnitOfWork, clock: Clock, up_to: uuid.UUID, category: Category | None = None
) -> None:
    """Up to the newest one that was on screen. A later one stays unread."""
    uow.authorise(UPDATE_INBOX)
    query = update(Delivery).where(_mine(uow), Delivery.id <= up_to, Delivery.read_at.is_(None))
    if category:
        of_category = select(Message.id).where(
            Message.society_id == uow.society_id, Message.category == category
        )
        query = query.where(Delivery.message_id.in_(of_category))
    uow.session.execute(query.values(read_at=clock.now()))


def mark_source_read(
    uow: SocietyUnitOfWork, clock: Clock, source_type: str, source_id: uuid.UUID
) -> None:
    """For use cases of other modules: the person has opened the thing itself."""
    about = select(Message.id).where(
        Message.society_id == uow.society_id,
        Message.source_type == source_type,
        Message.source_id == source_id,
    )
    uow.session.execute(
        update(Delivery)
        .where(_mine(uow), Delivery.message_id.in_(about), Delivery.read_at.is_(None))
        .values(read_at=clock.now())
    )


def unread_sources(uow: SocietyUnitOfWork, source_type: str) -> set[uuid.UUID]:
    """Things of this type about which the person has a message that they did not open."""
    return set(
        uow.session.scalars(
            select(Message.source_id)
            .join(Delivery, _shown())
            .where(_mine(uow), Delivery.read_at.is_(None), Message.source_type == source_type)
        )
    )


# Alerts on the phone


@dataclass(frozen=True)
class Choice:
    category: Category
    push: bool


def read_choices(uow: SocietyUnitOfWork) -> Sequence[Choice]:
    uow.authorise(READ_INBOX)
    chosen = {
        row.category: row.push
        for row in uow.session.scalars(
            select(Preference).where(
                Preference.society_id == uow.society_id,
                Preference.user_account_id == uow.context.actor.user_id,
            )
        )
    }
    return [Choice(category, chosen.get(category, True)) for category in OPTIONAL]


def choose(uow: SocietyUnitOfWork, clock: Clock, category: Category, *, push: bool) -> None:
    uow.authorise(UPDATE_INBOX)
    if category not in OPTIONAL:
        raise Invalid(fields=[FieldError("body.category", "always_on", "This cannot be changed")])
    values = {"push": push, "updated_at": clock.now()}
    uow.session.execute(
        insert(Preference)
        .values(
            id=new_id(),
            society_id=uow.society_id,
            user_account_id=uow.context.actor.user_id,
            category=category,
            **values,
        )
        .on_conflict_do_update(constraint="uq_preference_category", set_=values)
    )
