"""Outbox, relay and event processing across several societies."""

import uuid
from dataclasses import dataclass, field
from datetime import timedelta

import pytest
from sqlalchemy import func, select, text

from app.core.context import SYSTEM, PlatformContext
from app.core.database import Database, PlatformUnitOfWork, SocietyUnitOfWork
from app.core.events import (
    MAX_ATTEMPTS,
    EnterSociety,
    EventCatalogue,
    EventPayload,
    EventProcessor,
    PlatformEvent,
    Queue,
    Received,
    SocietyEvent,
    publish,
    publish_platform,
)
from app.core.relay import DispatchMessage, OutboxRelay, redelivery_delay
from app.core.tables import OutboxDispatch, ProcessedEvent
from app.modules.audit.infrastructure.tables import AuditRecord
from app.modules.audit.public import record_audit
from tests.conftest import FakeAccess, FakeClock, context_for


class Rang(EventPayload):
    bell_id: uuid.UUID


BELL_RANG = SocietyEvent("test.bell_rang.v1", Rang)
PLAN_CHANGED = PlatformEvent("test.plan_changed.v1", Rang)


@dataclass
class FakeQueue:
    messages: list[DispatchMessage] = field(default_factory=list)
    down: bool = False

    def send(self, message: DispatchMessage) -> None:
        if self.down:
            raise ConnectionError("queue is down")
        self.messages.append(message)


@dataclass
class Listener:
    clock: FakeClock
    failing: bool = False
    seen: list[tuple[uuid.UUID, uuid.UUID]] = field(default_factory=list)
    gave_up: list[uuid.UUID] = field(default_factory=list)

    def handle(self, uow: SocietyUnitOfWork, event: Received[Rang]) -> None:
        record_audit(
            uow,
            self.clock,
            action="test.heard",
            object_type="bell",
            object_id=event.payload.bell_id,
        )
        uow.session.flush()
        if self.failing:
            raise RuntimeError("handler broke")
        self.seen.append((uow.society_id, event.payload.bell_id))

    def give_up(self, uow: SocietyUnitOfWork, event: Received[Rang]) -> None:
        self.gave_up.append(event.event_id)


@dataclass
class World:
    app: Database
    clock: FakeClock
    access: FakeAccess
    queue: FakeQueue
    relay: OutboxRelay
    listener: Listener
    processor: EventProcessor

    def ring(self, society_id: uuid.UUID) -> uuid.UUID:
        with self.app.society_transaction(context_for(society_id), self.access) as uow:
            return publish(uow, BELL_RANG, Rang(bell_id=uuid.uuid7()), self.clock)

    def dispatch(self, society_id: uuid.UUID, event_id: uuid.UUID) -> OutboxDispatch:
        with self.app.society_transaction(context_for(society_id), self.access) as uow:
            return uow.session.scalars(
                select(OutboxDispatch).where(OutboxDispatch.event_id == event_id)
            ).one()

    def deliver_all(self) -> None:
        messages, self.queue.messages = self.queue.messages, []
        for message in messages:
            self.processor.process(message.event_id, message.event_type, message.society_id)


@pytest.fixture
def world(app_db: Database, relay_db: Database, clock: FakeClock, access: FakeAccess) -> World:
    listener, queue = Listener(clock), FakeQueue()
    catalogue = EventCatalogue()
    catalogue.add(BELL_RANG, ("test.listener", listener.handle, listener.give_up))
    return World(
        app=app_db,
        clock=clock,
        access=access,
        queue=queue,
        relay=OutboxRelay(relay_db, queue, clock),
        listener=listener,
        processor=EventProcessor(app_db, catalogue, access, clock),
    )


def test_events_of_many_societies_reach_their_own_society(world: World) -> None:
    societies = [uuid.uuid7() for _ in range(3)]
    events = {world.ring(society): society for society in societies}

    assert world.relay.run_once() == 3
    assert {m.event_id: m.society_id for m in world.queue.messages} == events
    world.deliver_all()

    assert [society for society, _ in world.listener.seen] == societies
    for event_id, society in events.items():
        assert world.dispatch(society, event_id).acknowledged_at == world.clock.now()
    world.clock.advance(timedelta(days=1))
    assert world.relay.run_once() == 0


def test_an_event_can_wait_for_its_moment(world: World, society_a: uuid.UUID) -> None:
    due = world.clock.now() + timedelta(hours=2)
    with world.app.society_transaction(context_for(society_a), world.access) as uow:
        publish(uow, BELL_RANG, Rang(bell_id=uuid.uuid7()), world.clock, not_before=due)
    assert world.relay.run_once() == 0
    world.clock.advance(timedelta(hours=2))
    assert world.relay.run_once() == 1


def test_a_task_waits_outside_a_transaction_and_is_done_once(
    world: World, society_a: uuid.UUID
) -> None:
    runs: list[uuid.UUID] = []
    broken = True

    def run(enter: EnterSociety, event: Received[Rang]) -> None:
        with enter() as uow:
            assert uow.society_id == society_a
            record_audit(
                uow, world.clock, action="step", object_type="bell", object_id=event.event_id
            )
        runs.append(event.payload.bell_id)
        if broken:
            raise RuntimeError("no answer from outside")

    catalogue = EventCatalogue()
    catalogue.add_task(BELL_RANG, "test.task", run, world.listener.give_up)
    world.processor = EventProcessor(world.app, catalogue, world.access, world.clock)
    event_id = world.ring(society_a)
    for _ in range(MAX_ATTEMPTS):
        world.relay.run_once()
        world.deliver_all()
        world.clock.advance(timedelta(hours=1))
    # Each step was kept, although the task failed.
    with world.app.society_transaction(context_for(society_a), world.access) as uow:
        steps = select(func.count()).where(AuditRecord.action == "step")
        assert uow.session.scalar(steps) == MAX_ATTEMPTS
    assert world.listener.gave_up == [event_id]

    broken = False
    again = world.ring(society_a)
    for _ in range(2):
        world.processor.process(again, BELL_RANG.name, society_a)
    assert len(runs) == MAX_ATTEMPTS + 1
    assert world.dispatch(society_a, again).acknowledged_at


def test_an_event_disappears_with_its_transaction(world: World, society_a: uuid.UUID) -> None:
    with pytest.raises(RuntimeError):
        with world.app.society_transaction(context_for(society_a), world.access) as uow:
            publish(uow, BELL_RANG, Rang(bell_id=uuid.uuid7()), world.clock)
            uow.session.flush()
            raise RuntimeError("the change failed")
    assert world.relay.run_once() == 0


def test_a_repeated_delivery_acts_once(world: World, society_a: uuid.UUID) -> None:
    event_id = world.ring(society_a)
    for _ in range(3):
        world.processor.process(event_id, BELL_RANG.name, society_a)
    assert len(world.listener.seen) == 1


def test_an_envelope_for_the_wrong_society_does_nothing(
    world: World, society_a: uuid.UUID, society_b: uuid.UUID
) -> None:
    event_id = world.ring(society_b)
    world.processor.process(event_id, BELL_RANG.name, society_a)
    assert world.listener.seen == []
    assert world.dispatch(society_b, event_id).acknowledged_at is None


def test_a_lost_message_is_sent_again(world: World, society_a: uuid.UUID) -> None:
    event_id = world.ring(society_a)
    world.relay.run_once()
    world.queue.messages.clear()  # Redis lost its memory.
    assert world.relay.run_once() == 0
    world.clock.advance(redelivery_delay(1))
    assert world.relay.run_once() == 1
    world.deliver_all()
    assert world.dispatch(society_a, event_id).acknowledged_at is not None


def test_a_queue_outage_does_not_use_up_attempts(world: World, society_a: uuid.UUID) -> None:
    event_id = world.ring(society_a)
    world.queue.down = True
    for _ in range(MAX_ATTEMPTS * 2):
        assert world.relay.run_once() == 0
        world.clock.advance(timedelta(seconds=5))
    row = world.dispatch(society_a, event_id)
    assert (row.attempts, row.published_at, row.abandoned_at) == (0, None, None)
    world.queue.down = False
    assert world.relay.run_once() == 1


def test_a_failing_handler_leaves_nothing_behind_and_is_retried(
    world: World, society_a: uuid.UUID
) -> None:
    event_id = world.ring(society_a)
    world.listener.failing = True
    world.relay.run_once()
    world.deliver_all()
    with world.app.society_transaction(context_for(society_a), world.access) as uow:
        assert uow.session.scalar(text("SELECT count(*) FROM audit.audit_record")) == 0
        assert uow.session.scalars(select(ProcessedEvent)).all() == []

    world.listener.failing = False
    world.clock.advance(redelivery_delay(1))
    world.relay.run_once()
    world.deliver_all()
    assert len(world.listener.seen) == 1
    assert world.dispatch(society_a, event_id).acknowledged_at is not None


def test_an_event_that_always_fails_is_abandoned_visibly(
    world: World, society_a: uuid.UUID
) -> None:
    event_id = world.ring(society_a)
    world.listener.failing = True
    for _ in range(MAX_ATTEMPTS):
        assert world.relay.run_once() == 1
        world.deliver_all()
        world.clock.advance(timedelta(hours=2))
    assert world.relay.run_once() == 0
    assert world.dispatch(society_a, event_id).abandoned_at is not None
    assert world.listener.gave_up == [event_id]


def test_an_event_no_worker_answers_is_abandoned_by_the_relay(
    world: World, society_a: uuid.UUID
) -> None:
    event_id = world.ring(society_a)
    for _ in range(MAX_ATTEMPTS + 1):
        world.relay.run_once()
        world.clock.advance(timedelta(hours=2))
    assert len(world.queue.messages) == MAX_ATTEMPTS
    assert world.dispatch(society_a, event_id).abandoned_at is not None


def test_two_relays_do_not_claim_the_same_row(
    world: World, relay_db: Database, society_a: uuid.UUID
) -> None:
    world.ring(society_a)
    with relay_db.transaction() as session:
        session.execute(select(OutboxDispatch.event_id).with_for_update()).all()
        assert world.relay.run_once() == 0
    assert world.relay.run_once() == 1


def test_a_platform_event_never_touches_a_society(
    platform_db: Database, relay_db: Database, clock: FakeClock, access: FakeAccess
) -> None:
    heard: list[uuid.UUID] = []

    def hear(_: PlatformUnitOfWork, event: Received[Rang]) -> None:
        heard.append(event.payload.bell_id)

    catalogue = EventCatalogue()
    catalogue.add_platform(PLAN_CHANGED, ("test.platform_listener", hear))
    queue, bell_id = FakeQueue(), uuid.uuid7()
    with platform_db.transaction() as session:
        uow = PlatformUnitOfWork(session, PlatformContext(SYSTEM, "test-request"))
        publish_platform(uow, PLAN_CHANGED, Rang(bell_id=bell_id), clock)
    OutboxRelay(relay_db, queue, clock).run_once()
    (message,) = queue.messages
    assert (message.society_id, message.queue) == (None, Queue.PLATFORM)
    processor = EventProcessor(platform_db, catalogue, access, clock)
    for _ in range(2):
        processor.process(message.event_id, message.event_type, message.society_id)
    assert heard == [bell_id]


@pytest.mark.parametrize("name", ["bell_rang", "test.BellRang.v1", "test.bell_rang"])
def test_event_names_follow_the_convention(name: str) -> None:
    with pytest.raises(ValueError, match="Not a valid"):
        SocietyEvent(name, Rang)
