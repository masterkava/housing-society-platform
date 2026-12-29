from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.modules.platform.application.staff_access import find_staff
from app.modules.platform.domain.staff import STAFF_ROLES
from app.modules.platform.infrastructure.tables import StaffMember
from app.shared.identifiers import new_id


def add_staff(
    session: Session, clock: Clock, *, subject: str, display_name: str, role: str
) -> StaffMember:
    if role not in STAFF_ROLES:
        raise ValueError(f"Unknown role. Use one of: {', '.join(STAFF_ROLES)}")
    if find_staff(session, subject) is not None:
        raise ValueError("This person is already a staff member")
    member = StaffMember(
        id=new_id(), subject=subject, display_name=display_name, role=role, created_at=clock.now()
    )
    session.add(member)
    return member
