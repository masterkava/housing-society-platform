"""Long work that a user can follow. The record lives in PostgreSQL, not in the queue."""

import uuid
from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel
from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import DomainError
from app.core.events import (
    EventCatalogue,
    EventPayload,
    Queue,
    Received,
    SocietyEvent,
    publish,
)
from app.core.logging import get_logger
from app.core.tables import Job
from app.shared.identifiers import new_id

log = get_logger(__name__)


class JobRequested(EventPayload):
    job_id: uuid.UUID


JOB_REQUESTED = SocietyEvent("core.job_requested.v1", JobRequested)


@dataclass(frozen=True)
class JobType[P: BaseModel]:
    name: str
    permission: str
    parameters: type[P]
    run: Callable[[SocietyUnitOfWork, P], dict[str, object]]
    queue: Queue = Queue.DEFAULT


def request_job[P: BaseModel](
    uow: SocietyUnitOfWork, job_type: JobType[P], parameters: P, clock: Clock
) -> Job:
    uow.authorise(job_type.permission)
    job = Job(
        id=new_id(),
        society_id=uow.society_id,
        type=job_type.name,
        parameters=parameters.model_dump(mode="json"),
        status="queued",
        created_by=uow.context.actor.user_id,
        created_at=clock.now(),
    )
    uow.session.add(job)
    publish(uow, JOB_REQUESTED, JobRequested(job_id=job.id), clock, queue=job_type.queue)
    return job


def find_job(uow: SocietyUnitOfWork, job_id: uuid.UUID) -> Job | None:
    return uow.session.scalar(select(Job).where(Job.society_id == uow.society_id, Job.id == job_id))


class JobRunner:
    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._types: dict[str, JobType[BaseModel]] = {}

    def add[P: BaseModel](self, job_type: JobType[P]) -> None:
        if job_type.name in self._types:
            raise ValueError(f"Job type registered twice: {job_type.name}")
        self._types[job_type.name] = job_type  # type: ignore[assignment]

    def register(self, catalogue: EventCatalogue) -> None:
        catalogue.add(JOB_REQUESTED, ("core.job_runner", self._run, self._give_up))

    def _run(self, uow: SocietyUnitOfWork, event: Received[JobRequested]) -> None:
        job = find_job(uow, event.payload.job_id)
        if job is None or job.status != "queued":
            return
        job_type = self._types[job.type]
        try:
            # A refusal undoes the job's own changes but keeps the failed status written below.
            with uow.session.begin_nested():
                # The job may have waited, and the user may have lost the right in the meantime.
                uow.authorise(job_type.permission)
                result = job_type.run(uow, job_type.parameters.model_validate(job.parameters))
        except DomainError as refusal:
            self._finish(job, "failed", error_code=refusal.code)
        else:
            self._finish(job, "succeeded", result=result)

    def _give_up(self, uow: SocietyUnitOfWork, event: Received[JobRequested]) -> None:
        job = find_job(uow, event.payload.job_id)
        if job is not None and job.status == "queued":
            self._finish(job, "failed", error_code="job.gave_up")

    def _finish(
        self,
        job: Job,
        status: str,
        *,
        result: dict[str, object] | None = None,
        error_code: str | None = None,
    ) -> None:
        job.status = status
        job.result = result
        job.error_code = error_code
        job.finished_at = self._clock.now()
        log.info("job_finished", job_id=job.id, job_type=job.type, status=status)
