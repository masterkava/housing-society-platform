from pydantic import BaseModel, ConfigDict
from sqlalchemy import text

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import DomainError
from app.core.jobs import JobType, request_job
from app.core.tables import Job
from app.modules.audit.public import record_audit

RUN_CHECK = "system.check.create"


class NoParameters(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CheckFailed(DomainError):
    code = "system.check_failed"
    title = "The system check found a problem"


def _run(uow: SocietyUnitOfWork, _: NoParameters) -> dict[str, object]:
    """Confirms, from inside a worker, that the database is really limiting us to one society."""
    row = uow.session.execute(
        text(
            "SELECT core.current_society_id() AS society_id, rolsuper OR rolbypassrls AS bypasses"
            " FROM pg_roles WHERE rolname = current_user"
        )
    ).one()
    if row.society_id != uow.society_id or row.bypasses:
        raise CheckFailed
    return {"isolation": "ok"}


system_check_job = JobType(
    name="system.check", permission=RUN_CHECK, parameters=NoParameters, run=_run
)


def request_system_check(uow: SocietyUnitOfWork, clock: Clock) -> Job:
    job = request_job(uow, system_check_job, NoParameters(), clock)
    record_audit(
        uow, clock, action="system.check.requested", object_type="core.job", object_id=job.id
    )
    return job
