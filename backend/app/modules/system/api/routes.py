import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import Depends

from app.core.database import SocietyUnitOfWork
from app.core.http import (
    ApiModel,
    ClockDep,
    IdempotentCommand,
    in_society,
    society_router,
)
from app.modules.system.application.read_job import READ_JOB, read_job
from app.modules.system.application.system_check import RUN_CHECK, request_system_check

router = society_router("system")


class JobView(ApiModel):
    id: uuid.UUID
    type: str
    status: Literal["queued", "succeeded", "failed"]
    result: dict[str, Any] | None
    error_code: str | None
    created_at: datetime
    finished_at: datetime | None


@router.post(
    "/system-checks",
    status_code=202,
    operation_id="requestSystemCheck",
    summary="Start a background check of this society's isolation",
)
def start_system_check(
    uow: Annotated[SocietyUnitOfWork, in_society(RUN_CHECK)],
    command: Annotated[IdempotentCommand, Depends()],
    clock: ClockDep,
) -> JobView:
    return command.run(
        uow,
        RUN_CHECK,
        None,
        JobView,
        lambda: JobView.model_validate(request_system_check(uow, clock)),
    )


@router.get("/jobs/{job_id}", operation_id="getJob", summary="Follow a background job")
def get_job(uow: Annotated[SocietyUnitOfWork, in_society(READ_JOB)], job_id: uuid.UUID) -> JobView:
    return JobView.model_validate(read_job(uow, job_id))
