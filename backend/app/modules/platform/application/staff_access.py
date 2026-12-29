import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import PermissionNotChecked
from app.core.errors import PermissionDenied
from app.modules.platform.domain.staff import STAFF_ROLES
from app.modules.platform.infrastructure.tables import StaffMember


@dataclass
class StaffUnitOfWork:
    """One transaction of one of our own people, with the `platform` role."""

    session: Session
    staff_id: uuid.UUID
    role: str
    request_id: str
    _checked: set[str] = field(default_factory=set)

    def authorise(self, permission: str) -> None:
        if permission not in STAFF_ROLES[self.role]:
            raise PermissionDenied
        self._checked.add(permission)

    def require_checked(self, permission: str) -> None:
        if permission not in self._checked:
            raise PermissionNotChecked(permission)


def find_staff(session: Session, subject: str) -> StaffMember | None:
    return session.scalar(
        select(StaffMember).where(StaffMember.subject == subject, StaffMember.ended_at.is_(None))
    )
