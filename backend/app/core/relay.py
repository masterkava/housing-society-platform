"""Moves dispatch rows from PostgreSQL to the queue, using the narrow `relay` role."""

import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol

from sqlalchemy import select, update

from app.core.clock import Clock
from app.core.database import Database
from app.core.events import MAX_ATTEMPTS
from app.core.logging import get_logger
from app.core.tables import OutboxDispatch

log = get_logger(__name__)

BATCH_SIZE = 100
FIRST_REDELIVERY = timedelta(minutes=2)
LONGEST_REDELIVERY = timedelta(hours=1)
QUEUE_DOWN_RETRY = timedelta(seconds=5)


@dataclass(frozen=True)
class DispatchMessage:
    event_id: uuid.UUID
    event_type: str
    society_id: uuid.UUID | None
    queue: str


class QueuePublisher(Protocol):
    def send(self, message: DispatchMessage) -> None: ...


def redelivery_delay(attempts: int) -> timedelta:
    return min(FIRST_REDELIVERY * 2 ** (attempts - 1), LONGEST_REDELIVERY)


class OutboxRelay:
    def __init__(self, database: Database, publisher: QueuePublisher, clock: Clock) -> None:
        self._database = database
        self._publisher = publisher
        self._clock = clock

    def run_once(self) -> int:
        """Claims due rows, commits, and only then talks to the queue.

        A crash after the claim is harmless: the row becomes due again after its delay.
        """
        messages = self._claim()
        sent: list[uuid.UUID] = []
        unsent: list[uuid.UUID] = []
        for position, message in enumerate(messages):
            try:
                self._publisher.send(message)
            except Exception:
                log.exception("queue_unavailable")
                unsent = [remaining.event_id for remaining in messages[position:]]
                break
            sent.append(message.event_id)
        self._record(sent, unsent)
        return len(sent)

    def _claim(self) -> list[DispatchMessage]:
        now = self._clock.now()
        messages: list[DispatchMessage] = []
        with self._database.transaction() as session:
            rows = session.execute(
                select(
                    OutboxDispatch.event_id,
                    OutboxDispatch.event_type,
                    OutboxDispatch.society_id,
                    OutboxDispatch.queue,
                    OutboxDispatch.attempts,
                )
                .where(
                    OutboxDispatch.acknowledged_at.is_(None),
                    OutboxDispatch.abandoned_at.is_(None),
                    OutboxDispatch.next_attempt_at <= now,
                )
                .order_by(OutboxDispatch.next_attempt_at)
                .limit(BATCH_SIZE)
                .with_for_update(skip_locked=True)
            ).all()
            for row in rows:
                if row.attempts >= MAX_ATTEMPTS:
                    values: dict[str, object] = {"abandoned_at": now}
                    log.error("event_abandoned", event_id=row.event_id, event_type=row.event_type)
                else:
                    attempts = row.attempts + 1
                    values = {
                        "attempts": attempts,
                        "next_attempt_at": now + redelivery_delay(attempts),
                    }
                    messages.append(
                        DispatchMessage(row.event_id, row.event_type, row.society_id, row.queue)
                    )
                session.execute(
                    update(OutboxDispatch)
                    .where(OutboxDispatch.event_id == row.event_id)
                    .values(**values)
                )
        return messages

    def _record(self, sent: list[uuid.UUID], unsent: list[uuid.UUID]) -> None:
        if not sent and not unsent:
            return
        now = self._clock.now()
        with self._database.transaction() as session:
            session.execute(
                update(OutboxDispatch)
                .where(OutboxDispatch.event_id.in_(sent))
                .values(published_at=now)
            )
            # An outage of the queue is not the event's fault and must not use up its attempts.
            session.execute(
                update(OutboxDispatch)
                .where(OutboxDispatch.event_id.in_(unsent))
                .values(
                    attempts=OutboxDispatch.attempts - 1, next_attempt_at=now + QUEUE_DOWN_RETRY
                )
            )
