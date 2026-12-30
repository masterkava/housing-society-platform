"""What people told the society about a tenant who never came."""

from datetime import datetime

from sqlalchemy import ColumnElement, select

from app.core.database import SocietyUnitOfWork
from app.core.retention import OldRecords, count_rows, delete_rows
from app.modules.residency.domain.lifecycle import CAME_TO_NOTHING
from app.modules.residency.infrastructure.tables import (
    Application,
    ApplicationStep,
    VerificationCheck,
)


def _old(before: datetime) -> tuple[ColumnElement[bool], ...]:
    return Application.status.in_(CAME_TO_NOTHING), Application.updated_at < before


def _delete(uow: SocietyUnitOfWork, before: datetime, limit: int) -> int:
    ids = uow.session.scalars(
        select(Application.id)
        .where(Application.society_id == uow.society_id, *_old(before))
        .limit(limit)
    ).all()
    for table in (ApplicationStep, VerificationCheck):
        delete_rows(uow, table, None, table.application_id.in_(ids))
    return delete_rows(uow, Application, None, Application.id.in_(ids))


OLD_APPLICATIONS = OldRecords(
    "applications", lambda uow, before: count_rows(uow, Application, *_old(before)), _delete
)
