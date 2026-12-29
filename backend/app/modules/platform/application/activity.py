import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select

from app.modules.audit.public import list_platform_audit
from app.modules.platform.application.staff_access import StaffUnitOfWork
from app.modules.platform.domain.staff import READ_AUDIT
from app.modules.platform.infrastructure.tables import SocietyRegistration, StaffMember
from app.shared.pagination import Page


@dataclass(frozen=True)
class Activity:
    id: uuid.UUID
    occurred_at: datetime
    staff_name: str
    action: str
    object_id: uuid.UUID
    society_name: str | None
    reason: str | None
    changes: dict[str, Any]


def list_activity(
    uow: StaffUnitOfWork,
    *,
    limit: int,
    cursor: str | None = None,
    society_id: uuid.UUID | None = None,
) -> Page[Activity]:
    """What our own staff did, newest first."""
    uow.authorise(READ_AUDIT)
    page = list_platform_audit(uow.session, limit=limit, cursor=cursor, object_id=society_id)
    staff = {row.staff_id for row in page.items}
    objects = {row.object_id for row in page.items}
    names = {
        row.id: row.display_name
        for row in uow.session.execute(
            select(StaffMember.id, StaffMember.display_name).where(StaffMember.id.in_(staff))
        )
    }
    societies = {
        row.society_id: row.name
        for row in uow.session.execute(
            select(SocietyRegistration.society_id, SocietyRegistration.name).where(
                SocietyRegistration.society_id.in_(objects)
            )
        )
    }
    return Page(
        [
            Activity(
                row.id,
                row.occurred_at,
                names[row.staff_id],
                row.action,
                row.object_id,
                societies.get(row.object_id),
                row.reason,
                row.changes,
            )
            for row in page.items
        ],
        page.next_cursor,
    )
