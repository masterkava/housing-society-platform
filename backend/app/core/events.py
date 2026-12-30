"""Events written in the same transaction as the change they describe (ADR-009, ADR-028).

Delivery is at least once. `EventProcessor` makes each consumer's effect happen once.
"""

import enum
import re
import uuid
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.access import AccessPolicy
from app.core.clock import Clock
from app.core.context import SYSTEM, Actor, PlatformContext, SocietyContext
from app.core.database import Database, PlatformUnitOfWork, SocietyUnitOfWork, enter_society
from app.core.logging import get_logger, start_log_context
from app.core.tables import (
    OutboxDispatch,
    OutboxEvent,
    PlatformOutboxEvent,
    PlatformProcessedEvent,
    ProcessedEvent,
)
from app.shared.identifiers import new_id

log = get_logger(__name__)

MAX_ATTEMPTS = 10

_EVENT_NAME = re.compile(r"^[a-z_]+\.[a-z_]+\.v[1-9]\d*$")


class Queue(enum.StrEnum):
    CRITICAL = "critical"
    DEFAULT = "default"
    BULK = "bulk"
    PLATFORM = "platform"


class EventPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


@dataclass(frozen=True)
class SocietyEvent[P: EventPayload]:
    name: str
    payload: type[P]
    queue: Queue = Queue.DEFAULT

    def __post_init__(self) -> None:
        if not _EVENT_NAME.match(self.name) or self.queue is Queue.PLATFORM:
            raise ValueError(f"Not a valid society event: {self.name}")


@dataclass(frozen=True)
class PlatformEvent[P: EventPayload]:
    name: str
    payload: type[P]

    def __post_init__(self) -> None:
        if not _EVENT_NAME.match(self.name):
            raise ValueError(f"Not a valid platform event: {self.name}")


@dataclass(frozen=True)
class Received[P: EventPayload]:
    event_id: uuid.UUID
    payload: P
    occurred_at: datetime


@dataclass(frozen=True)
class SocietyConsumer:
    name: str
    handle: Callable[[SocietyUnitOfWork, Received[EventPayload]], None]
    # Called once when every attempt has failed, so that a person can see the failure.
    give_up: Callable[[SocietyUnitOfWork, Received[EventPayload]], None] | None = None


type EnterSociety = Callable[[], AbstractContextManager[SocietyUnitOfWork]]


@dataclass(frozen=True)
class SocietyTask:
    """Work that calls an outside service. No transaction is open while it waits for an answer.

    `run` opens short transactions of its own. A crash can make it run again, so it records its
    progress and skips what is done.
    """

    name: str
    run: Callable[[EnterSociety, Received[EventPayload]], None]
    give_up: Callable[[SocietyUnitOfWork, Received[EventPayload]], None] | None = None


@dataclass(frozen=True)
class PlatformConsumer:
    name: str
    handle: Callable[[PlatformUnitOfWork, Received[EventPayload]], None]


class EventCatalogue:
    """All event types and their consumers, filled in once at start-up."""

    def __init__(self) -> None:
        self.society: dict[
            str, tuple[SocietyEvent[EventPayload], Sequence[SocietyConsumer | SocietyTask]]
        ] = {}
        self.platform: dict[str, tuple[PlatformEvent[EventPayload], list[PlatformConsumer]]] = {}

    def add[P: EventPayload](
        self,
        event: SocietyEvent[P],
        *consumers: tuple[
            str,
            Callable[[SocietyUnitOfWork, Received[P]], None],
            Callable[[SocietyUnitOfWork, Received[P]], None] | None,
        ],
    ) -> None:
        self._refuse_duplicate(event.name)
        self.society[event.name] = (
            event,
            [SocietyConsumer(*consumer) for consumer in consumers],  # type: ignore[arg-type]
        )

    def add_task[P: EventPayload](
        self,
        event: SocietyEvent[P],
        name: str,
        run: Callable[[EnterSociety, Received[P]], None],
        give_up: Callable[[SocietyUnitOfWork, Received[P]], None],
    ) -> None:
        self._refuse_duplicate(event.name)
        self.society[event.name] = (event, [SocietyTask(name, run, give_up)])  # type: ignore[arg-type]

    def add_platform[P: EventPayload](
        self,
        event: PlatformEvent[P],
        *consumers: tuple[str, Callable[[PlatformUnitOfWork, Received[P]], None]],
    ) -> None:
        self._refuse_duplicate(event.name)
        self.platform[event.name] = (
            event,
            [PlatformConsumer(*consumer) for consumer in consumers],  # type: ignore[arg-type]
        )

    def _refuse_duplicate(self, name: str) -> None:
        if name in self.society or name in self.platform:
            raise ValueError(f"Event registered twice: {name}")


def _add_dispatch(
    session: Session,
    *,
    event_id: uuid.UUID,
    society_id: uuid.UUID | None,
    event_type: str,
    queue: Queue,
    now: datetime,
    due: datetime | None = None,
) -> None:
    session.add(
        OutboxDispatch(
            event_id=event_id,
            society_id=society_id,
            event_type=event_type,
            queue=queue.value,
            created_at=now,
            next_attempt_at=due or now,
            # Given here, so that nothing has to be read back. The platform may write a row for a
            # society but not see it.
            attempts=0,
        )
    )


def publish[P: EventPayload](
    uow: SocietyUnitOfWork,
    event: SocietyEvent[P],
    payload: P,
    clock: Clock,
    *,
    queue: Queue | None = None,
    not_before: datetime | None = None,
) -> uuid.UUID:
    """`not_before` holds the event back until that moment."""
    event_id, now = new_id(), clock.now()
    uow.session.add(
        OutboxEvent(
            id=event_id,
            society_id=uow.society_id,
            type=event.name,
            payload=payload.model_dump(mode="json"),
            actor_user_id=uow.context.actor.user_id,
            request_id=uow.context.request_id,
            created_at=now,
        )
    )
    _add_dispatch(
        uow.session,
        event_id=event_id,
        society_id=uow.society_id,
        event_type=event.name,
        queue=queue or event.queue,
        now=now,
        due=not_before,
    )
    return event_id


def publish_platform[P: EventPayload](
    uow: PlatformUnitOfWork, event: PlatformEvent[P], payload: P, clock: Clock
) -> uuid.UUID:
    event_id, now = new_id(), clock.now()
    uow.session.add(
        PlatformOutboxEvent(
            id=event_id,
            type=event.name,
            payload=payload.model_dump(mode="json"),
            actor_user_id=uow.context.actor.user_id,
            request_id=uow.context.request_id,
            created_at=now,
        )
    )
    _add_dispatch(
        uow.session,
        event_id=event_id,
        society_id=None,
        event_type=event.name,
        queue=Queue.PLATFORM,
        now=now,
    )
    return event_id


class EventProcessor:
    """Runs the consumers of one event.

    It never raises for a failed handler. The dispatch row stays unacknowledged, and the relay
    sends it again later. That is the only retry mechanism, so a crash and an error behave alike.
    """

    def __init__(
        self, database: Database, catalogue: EventCatalogue, access: AccessPolicy, clock: Clock
    ) -> None:
        self._database = database
        self._catalogue = catalogue
        self._access = access
        self._clock = clock

    def process(self, event_id: uuid.UUID, event_type: str, society_id: uuid.UUID | None) -> None:
        start_log_context(event_id=event_id, event_type=event_type, society_id=society_id)
        try:
            if society_id is None:
                self._process_platform(event_id, event_type)
            else:
                self._process_society(event_id, event_type, society_id)
        except Exception:
            # Includes an event type this version does not know, during a rolling deployment.
            log.exception("event_failed")

    # Society events

    def _process_society(self, event_id: uuid.UUID, event_type: str, society_id: uuid.UUID) -> None:
        event, consumers = self._catalogue.society[event_type]
        failed = False
        for consumer in consumers:
            try:
                run = self._run_task if isinstance(consumer, SocietyTask) else self._run_consumer
                found = run(event, consumer, event_id, society_id)  # type: ignore[arg-type]
            except Exception:
                log.exception("event_consumer_failed", consumer=consumer.name)
                failed = True
                continue
            if not found:
                # The envelope names an event that this society does not have.
                log.error("event_not_in_society")
                return
        if failed:
            self._give_up_if_exhausted(event, consumers, event_id, society_id)
        else:
            self._acknowledge(event_id, society_id)

    def _load[P: EventPayload](
        self, session: Session, event: SocietyEvent[P], event_id: uuid.UUID, society_id: uuid.UUID
    ) -> tuple[SocietyUnitOfWork, Received[P]] | None:
        envelope = SocietyContext(society_id=society_id, actor=SYSTEM, request_id=str(event_id))
        enter_society(session, envelope, self._access)
        row = session.scalar(
            select(OutboxEvent).where(
                OutboxEvent.society_id == society_id,
                OutboxEvent.id == event_id,
                OutboxEvent.type == event.name,
            )
        )
        if row is None:
            return None
        context = SocietyContext(
            society_id=society_id, actor=Actor(row.actor_user_id), request_id=row.request_id
        )
        start_log_context(
            event_id=event_id,
            event_type=event.name,
            society_id=society_id,
            request_id=row.request_id,
        )
        received = Received(event_id, event.payload.model_validate(row.payload), row.created_at)
        return enter_society(session, context, self._access), received

    def _run_consumer(
        self,
        event: SocietyEvent[EventPayload],
        consumer: SocietyConsumer,
        event_id: uuid.UUID,
        society_id: uuid.UUID,
    ) -> bool:
        with self._database.transaction() as session:
            loaded = self._load(session, event, event_id, society_id)
            if loaded is None:
                return False
            # A second delivery waits here for the first one, then finds the row and stops.
            first_time = session.scalar(
                insert(ProcessedEvent)
                .values(
                    society_id=society_id,
                    event_id=event_id,
                    consumer=consumer.name,
                    processed_at=self._clock.now(),
                )
                .on_conflict_do_nothing()
                .returning(ProcessedEvent.event_id)
            )
            if first_time is not None:
                consumer.handle(*loaded)
        return True

    def _run_task(
        self,
        event: SocietyEvent[EventPayload],
        task: SocietyTask,
        event_id: uuid.UUID,
        society_id: uuid.UUID,
    ) -> bool:
        with self._database.transaction() as session:
            loaded = self._load(session, event, event_id, society_id)
            if loaded is None:
                return False
            uow, received = loaded
            if session.get(ProcessedEvent, (society_id, event_id, task.name)):
                return True
        context = uow.context
        task.run(lambda: self._database.society_transaction(context, self._access), received)
        with self._database.society_transaction(context, self._access) as after:
            after.session.execute(
                insert(ProcessedEvent)
                .values(
                    society_id=society_id,
                    event_id=event_id,
                    consumer=task.name,
                    processed_at=self._clock.now(),
                )
                .on_conflict_do_nothing()
            )
        return True

    def _acknowledge(self, event_id: uuid.UUID, society_id: uuid.UUID) -> None:
        context = SocietyContext(society_id=society_id, actor=SYSTEM, request_id=str(event_id))
        with self._database.society_transaction(context, self._access) as uow:
            uow.session.execute(
                update(OutboxDispatch)
                .where(OutboxDispatch.society_id == society_id, OutboxDispatch.event_id == event_id)
                .values(acknowledged_at=self._clock.now())
            )

    def _give_up_if_exhausted(
        self,
        event: SocietyEvent[EventPayload],
        consumers: Sequence[SocietyConsumer | SocietyTask],
        event_id: uuid.UUID,
        society_id: uuid.UUID,
    ) -> None:
        with self._database.transaction() as session:
            loaded = self._load(session, event, event_id, society_id)
            if loaded is None:
                return
            abandoned = session.scalar(
                update(OutboxDispatch)
                .where(
                    OutboxDispatch.society_id == society_id,
                    OutboxDispatch.event_id == event_id,
                    OutboxDispatch.attempts >= MAX_ATTEMPTS,
                    OutboxDispatch.abandoned_at.is_(None),
                )
                .values(abandoned_at=self._clock.now())
                .returning(OutboxDispatch.event_id)
            )
            if abandoned is None:
                return
            done = set(
                session.scalars(
                    select(ProcessedEvent.consumer).where(
                        ProcessedEvent.society_id == society_id,
                        ProcessedEvent.event_id == event_id,
                    )
                )
            )
            for consumer in consumers:
                if consumer.name not in done and consumer.give_up is not None:
                    consumer.give_up(*loaded)
        log.error("event_abandoned")

    # Platform events

    def _process_platform(self, event_id: uuid.UUID, event_type: str) -> None:
        event, consumers = self._catalogue.platform[event_type]
        for consumer in consumers:
            with self._database.transaction() as session:
                row = session.scalar(
                    select(PlatformOutboxEvent).where(
                        PlatformOutboxEvent.id == event_id, PlatformOutboxEvent.type == event_type
                    )
                )
                if row is None:
                    log.error("platform_event_not_found")
                    return
                first_time = session.scalar(
                    insert(PlatformProcessedEvent)
                    .values(
                        event_id=event_id, consumer=consumer.name, processed_at=self._clock.now()
                    )
                    .on_conflict_do_nothing()
                    .returning(PlatformProcessedEvent.event_id)
                )
                if first_time is not None:
                    context = PlatformContext(Actor(row.actor_user_id), row.request_id)
                    consumer.handle(
                        PlatformUnitOfWork(session, context),
                        Received(
                            event_id, event.payload.model_validate(row.payload), row.created_at
                        ),
                    )
        with self._database.transaction() as session:
            session.execute(
                update(OutboxDispatch)
                .where(OutboxDispatch.event_id == event_id)
                .values(acknowledged_at=self._clock.now())
            )
