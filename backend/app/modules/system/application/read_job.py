import uuid

from app.core.database import SocietyUnitOfWork
from app.core.errors import NotFound
from app.core.jobs import find_job
from app.core.tables import Job

READ_JOB = "system.job.read"


def read_job(uow: SocietyUnitOfWork, job_id: uuid.UUID) -> Job:
    uow.authorise(READ_JOB)
    job = find_job(uow, job_id)
    if job is None:
        raise NotFound
    return job
