"""Messages of a society to its members: written at once into the app, then sent to their phones."""

import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from sqlalchemy import ColumnElement, and_, func, insert, or_, select, update

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.events import EnterSociety, EventPayload, Queue, Received, SocietyEvent, publish
from app.core.logging import get_logger
from app.modules.notifications.application.send_account_message import SendFailed
from app.modules.notifications.domain.templates import ALWAYS, TEMPLATES, phone_may_ring_at
from app.modules.notifications.infrastructure.tables import Delivery, Message, Preference
from app.shared.identifiers import new_id

log = get_logger(__name__)

# Alerts that one process sends before it writes down what became of them.
BATCH = 50
# After this time a claimed alert belongs to a process that has died. It may then ring twice.
ABANDONED = timedelta(minutes=10)
# More people than this is a mass message, which must not hold others back.
FEW = 25


class MessageDue(EventPayload):
    message_id: uuid.UUID


MESSAGE_DUE = SocietyEvent("notifications.message_due.v1", MessageDue)


class AlertsWaiting(Exception):
    """Some alerts did not get through yet. The outbox tries again later."""


@dataclass(frozen=True)
class NewMessage:
    template: str
    values: Mapping[str, str]
    source_type: str
    source_id: uuid.UUID
    # Rings at night too. Emergencies and the gate always do.
    urgent: bool = False
    # Many people get one of their own at the same moment, such as their bills. Their alerts must
    # not hold others back.
    one_of_many: bool = False


def tell_members(
    uow: SocietyUnitOfWork, clock: Clock, new: NewMessage, user_ids: Collection[uuid.UUID]
) -> None:
    """For use cases of other modules, which decide who is told. Call it once for each fact, from an
    event consumer when there are many people.

    `user_ids` are accounts of people who belong to the society now.
    """
    people = set(user_ids)
    if not people:
        return
    now, template = clock.now(), TEMPLATES[new.template]
    message = Message(
        id=new_id(),
        society_id=uow.society_id,
        template=new.template,
        category=template.category,
        title=template.title.format(**new.values),
        body=template.body.format(**new.values),
        source_type=new.source_type,
        source_id=new.source_id,
        created_at=now,
    )
    uow.session.add(message)
    uow.session.flush()
    silent = set(
        uow.session.scalars(
            select(Preference.user_account_id).where(
                Preference.society_id == uow.society_id,
                Preference.category == template.category,
                Preference.push.is_(False),
            )
        )
        if template.category not in ALWAYS
        else ()
    )

    def row(user_id: uuid.UUID, channel: str, status: str) -> dict[str, object]:
        return {
            "id": new_id(),
            "society_id": uow.society_id,
            "message_id": message.id,
            "user_account_id": user_id,
            "channel": channel,
            "status": status,
            "created_at": now,
            "finished_at": now if status == "sent" else None,
        }

    uow.session.execute(insert(Delivery), [row(one, "in_app", "sent") for one in people])
    ringing = people - silent
    if not ringing:
        return
    uow.session.execute(insert(Delivery), [row(one, "push", "pending") for one in ringing])
    if template.category in ALWAYS:
        queue = Queue.CRITICAL
    else:
        mass = new.one_of_many or len(ringing) > FEW
        queue = Queue.BULK if mass else Queue.DEFAULT
    publish(
        uow,
        MESSAGE_DUE,
        MessageDue(message_id=message.id),
        clock,
        queue=queue,
        not_before=phone_may_ring_at(template.category, now, urgent=new.urgent),
    )


def withdraw_messages(
    uow: SocietyUnitOfWork, clock: Clock, source_type: str, source_id: uuid.UUID
) -> None:
    """Takes them out of the app and stops alerts that wait. A phone that rang has rung."""
    now = clock.now()
    ids = uow.session.scalars(
        update(Message)
        .where(_about(uow, source_type, [source_id]), Message.withdrawn_at.is_(None))
        .values(withdrawn_at=now)
        .returning(Message.id)
    ).all()
    uow.session.execute(
        update(Delivery)
        .where(
            Delivery.society_id == uow.society_id,
            Delivery.message_id.in_(ids),
            Delivery.status == "pending",
        )
        .values(status="cancelled", finished_at=now)
    )


def _about(
    uow: SocietyUnitOfWork, source_type: str, source_ids: Collection[uuid.UUID]
) -> ColumnElement[bool]:
    return and_(
        Message.society_id == uow.society_id,
        Message.source_type == source_type,
        Message.source_id.in_(source_ids),
    )


# What became of a message


@dataclass(frozen=True)
class Reached:
    """What one person got. `alert` is None if they turned alerts off."""

    read_at: datetime | None
    alert: str | None


def who_was_reached(
    uow: SocietyUnitOfWork,
    source_type: str,
    source_id: uuid.UUID,
    user_ids: Collection[uuid.UUID] | None = None,
) -> dict[uuid.UUID, Reached]:
    query = (
        select(Delivery.user_account_id, Delivery.channel, Delivery.status, Delivery.read_at)
        .join(Message, _of_message())
        .where(_about(uow, source_type, [source_id]))
    )
    if user_ids is not None:
        query = query.where(Delivery.user_account_id.in_(user_ids))
    read: dict[uuid.UUID, datetime | None] = {}
    alerts: dict[uuid.UUID, str] = {}
    for row in uow.session.execute(query):
        if row.channel == "in_app":
            read[row.user_account_id] = row.read_at
        else:
            alerts[row.user_account_id] = row.status
    return {one: Reached(read_at, alerts.get(one)) for one, read_at in read.items()}


@dataclass(frozen=True)
class Reach:
    """How many people have it in the app, opened it, and got an alert on the phone."""

    told: int = 0
    read: int = 0
    alerts_sent: int = 0
    alerts_waiting: int = 0
    alerts_failed: int = 0


def reach_of(
    uow: SocietyUnitOfWork, source_type: str, source_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, Reach]:
    in_app, push = Delivery.channel == "in_app", Delivery.channel == "push"
    rows = uow.session.execute(
        select(
            Message.source_id,
            func.count().filter(in_app),
            func.count(Delivery.read_at),
            func.count().filter(push, Delivery.status == "sent"),
            func.count().filter(push, Delivery.status.in_(("pending", "sending"))),
            func.count().filter(push, Delivery.status == "failed"),
        )
        .join(Message, _of_message())
        .where(_about(uow, source_type, source_ids))
        .group_by(Message.source_id)
    )
    return {source_id: Reach(*counts) for source_id, *counts in rows}


def _of_message() -> ColumnElement[bool]:
    return and_(Message.society_id == Delivery.society_id, Message.id == Delivery.message_id)


# Alerts on the phone


@dataclass(frozen=True)
class PhoneAlert:
    """The adapter knows the phones of the person. It must not log whom it writes to."""

    user_account_id: uuid.UUID
    society_id: uuid.UUID
    text: str
    # What the app opens.
    source_type: str
    source_id: uuid.UUID


class AlertProvider(Protocol):
    """Port for a push service. An adapter sets its own short timeout."""

    name: str

    def send(self, alert: PhoneAlert) -> str:
        """Returns the provider's message id, or raises `SendFailed`."""


@dataclass(frozen=True)
class _Outcome:
    delivery_id: uuid.UUID
    status: str
    provider: str | None = None
    provider_message_id: str | None = None


class AlertSender:
    """Sends the alerts of one message. Without a provider they fail, and the app still has it."""

    def __init__(self, clock: Clock, providers: Sequence[AlertProvider]) -> None:
        self._clock = clock
        self._providers = providers

    def run(self, enter: EnterSociety, event: Received[MessageDue]) -> None:
        message_id, after = event.payload.message_id, uuid.UUID(int=0)
        while alerts := self._claim(enter, message_id, after):
            outcomes = [self._send(delivery_id, alert) for delivery_id, alert in alerts]
            self._record(enter, outcomes)
            after = alerts[-1][0]
        with enter() as uow:
            waiting = uow.session.scalar(
                select(func.count()).where(self._open(uow, message_id)).select_from(Delivery)
            )
        if waiting:
            raise AlertsWaiting(f"{waiting} alerts wait")

    def give_up(self, uow: SocietyUnitOfWork, event: Received[MessageDue]) -> None:
        uow.session.execute(
            update(Delivery)
            .where(self._open(uow, event.payload.message_id))
            .values(status="failed", finished_at=self._clock.now())
        )

    def _open(self, uow: SocietyUnitOfWork, message_id: uuid.UUID) -> ColumnElement[bool]:
        return and_(
            Delivery.society_id == uow.society_id,
            Delivery.message_id == message_id,
            Delivery.status.in_(("pending", "sending")),
        )

    def _claim(
        self, enter: EnterSociety, message_id: uuid.UUID, after: uuid.UUID
    ) -> list[tuple[uuid.UUID, PhoneAlert]]:
        now = self._clock.now()
        with enter() as uow:
            rows = uow.session.execute(
                select(Delivery, Message)
                .join(Message, _of_message())
                .where(
                    self._open(uow, message_id),
                    Delivery.id > after,
                    or_(Delivery.status == "pending", Delivery.claimed_at < now - ABANDONED),
                )
                .order_by(Delivery.id)
                .limit(BATCH)
                .with_for_update(of=Delivery, skip_locked=True)
            ).all()
            for delivery, _ in rows:
                delivery.status = "sending"
                delivery.claimed_at = now
            return [
                (
                    delivery.id,
                    PhoneAlert(
                        delivery.user_account_id,
                        uow.society_id,
                        TEMPLATES[message.template].alert,
                        message.source_type,
                        message.source_id,
                    ),
                )
                for delivery, message in rows
            ]

    def _send(self, delivery_id: uuid.UUID, alert: PhoneAlert) -> _Outcome:
        temporary = False
        for provider in self._providers:
            try:
                return _Outcome(delivery_id, "sent", provider.name, provider.send(alert))
            except SendFailed as failure:
                log.warning("provider_failed", provider=provider.name, reason=str(failure))
                temporary = temporary or failure.temporary
        return _Outcome(delivery_id, "pending" if temporary else "failed")

    def _record(self, enter: EnterSociety, outcomes: Sequence[_Outcome]) -> None:
        now = self._clock.now()
        with enter() as uow:
            for one in outcomes:
                uow.session.execute(
                    update(Delivery)
                    .where(Delivery.society_id == uow.society_id, Delivery.id == one.delivery_id)
                    .values(
                        status=one.status,
                        provider=one.provider,
                        provider_message_id=one.provider_message_id,
                        finished_at=None if one.status == "pending" else now,
                    )
                )
