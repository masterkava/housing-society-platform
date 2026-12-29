"""The sample job, from request to result."""

import uuid

import pytest

from app.core.database import Database, SocietyUnitOfWork
from app.core.errors import Conflict
from app.core.events import EventCatalogue, EventProcessor
from app.core.jobs import JOB_REQUESTED, JobRunner, JobType, find_job, request_job
from app.core.relay import OutboxRelay
from app.core.tables import Job
from app.entrypoints.composition import build_catalogue
from app.modules.audit.public import record_audit
from app.modules.system.application.system_check import (
    RUN_CHECK,
    NoParameters,
    request_system_check,
)
from tests.conftest import FakeAccess, FakeClock, context_for
from tests.test_events import FakeQueue

USER = uuid.uuid7()


def read(database: Database, society_id: uuid.UUID, job_id: uuid.UUID) -> Job:
    with database.society_transaction(context_for(society_id), FakeAccess()) as uow:
        job = find_job(uow, job_id)
        assert job is not None
        return job


def run_everything(relay_db: Database, processor: EventProcessor, clock: FakeClock) -> None:
    queue = FakeQueue()
    OutboxRelay(relay_db, queue, clock).run_once()
    for message in queue.messages:
        processor.process(message.event_id, message.event_type, message.society_id)


def test_the_system_check_succeeds(
    app_db: Database, relay_db: Database, clock: FakeClock, society_a: uuid.UUID
) -> None:
    access = FakeAccess()
    with app_db.society_transaction(context_for(society_a, USER), access) as uow:
        job_id = request_system_check(uow, clock).id
    processor = EventProcessor(app_db, build_catalogue(clock), access, clock)
    run_everything(relay_db, processor, clock)
    job = read(app_db, society_a, job_id)
    assert (job.status, job.result, job.finished_at) == (
        "succeeded",
        {"isolation": "ok"},
        clock.now(),
    )


def test_a_job_fails_when_the_user_lost_the_right_while_it_waited(
    app_db: Database, relay_db: Database, clock: FakeClock, society_a: uuid.UUID
) -> None:
    with app_db.society_transaction(context_for(society_a, USER), FakeAccess()) as uow:
        job_id = request_system_check(uow, clock).id
    access = FakeAccess(denied={RUN_CHECK})
    processor = EventProcessor(app_db, build_catalogue(clock), access, clock)
    run_everything(relay_db, processor, clock)
    job = read(app_db, society_a, job_id)
    assert (job.status, job.error_code) == ("failed", "access.denied")


def test_a_job_pointed_at_another_society_does_nothing(
    app_db: Database, clock: FakeClock, society_a: uuid.UUID, society_b: uuid.UUID
) -> None:
    from app.core.events import publish
    from app.core.jobs import JobRequested

    access = FakeAccess()
    with app_db.society_transaction(context_for(society_b, USER), access) as uow:
        job_id = request_system_check(uow, clock).id
    with app_db.society_transaction(context_for(society_a, USER), access) as uow:
        event_id = publish(uow, JOB_REQUESTED, JobRequested(job_id=job_id), clock)
    processor = EventProcessor(app_db, build_catalogue(clock), access, clock)
    processor.process(event_id, JOB_REQUESTED.name, society_a)
    assert read(app_db, society_b, job_id).status == "queued"


def test_a_refused_job_keeps_no_partial_work(
    app_db: Database, relay_db: Database, clock: FakeClock, society_a: uuid.UUID
) -> None:
    def refuse(uow: SocietyUnitOfWork, _: NoParameters) -> dict[str, object]:
        record_audit(uow, clock, action="partial", object_type="o", object_id=uuid.uuid7())
        uow.session.flush()
        raise Conflict(code="test.refused")

    job_type = JobType("test.refusing", "test.thing.create", NoParameters, refuse)
    runner, catalogue, access = JobRunner(clock), EventCatalogue(), FakeAccess()
    runner.add(job_type)
    runner.register(catalogue)
    with pytest.raises(ValueError, match="registered twice"):
        runner.add(job_type)
    with app_db.society_transaction(context_for(society_a, USER), access) as uow:
        job_id = request_job(uow, job_type, NoParameters(), clock).id
    run_everything(relay_db, EventProcessor(app_db, catalogue, access, clock), clock)
    job = read(app_db, society_a, job_id)
    assert (job.status, job.error_code) == ("failed", "test.refused")
    with app_db.society_transaction(context_for(society_a), access) as uow:
        from app.modules.audit.application.list_audit_records import list_audit_records

        assert list_audit_records(uow, limit=10).items == []
