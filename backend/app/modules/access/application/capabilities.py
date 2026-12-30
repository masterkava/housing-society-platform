import uuid
from dataclasses import dataclass

from sqlalchemy import select

from app.core.database import SocietyUnitOfWork, UserUnitOfWork
from app.modules.access.application.policy import AccessControl
from app.modules.access.domain.catalogue import PERMISSIONS
from app.modules.access.domain.decision import building_permissions, society_permissions
from app.modules.access.infrastructure.tables import SocietyMembership
from app.modules.platform.public import SocietyStatus, read_names, read_status

READ_CAPABILITIES = "access.capability.read"


@dataclass(frozen=True)
class MySociety:
    society_id: uuid.UUID
    name: str
    status: SocietyStatus


@dataclass(frozen=True)
class Capabilities:
    society_status: SocietyStatus
    permissions: list[str]
    # What they may do in some buildings only.
    in_buildings: list[str]


def list_my_societies(user: UserUnitOfWork) -> list[MySociety]:
    ids = user.session.scalars(
        select(SocietyMembership.society_id).where(
            SocietyMembership.user_account_id == user.user_id,
            SocietyMembership.ended_at.is_(None),
        )
    ).all()
    found = read_names(user.session, ids)
    return sorted(
        (MySociety(society_id, row.name, row.status) for society_id, row in found.items()),
        key=lambda society: (society.name, society.society_id),
    )


def read_capabilities(uow: SocietyUnitOfWork, access: AccessControl) -> Capabilities:
    """What an app shows. The server checks every action again."""
    uow.authorise(READ_CAPABILITIES)
    status = read_status(uow.session, uow.society_id) or SocietyStatus.CLOSED
    roles = access.roles_of(uow.session, uow.context)

    def now(granted: frozenset[str]) -> list[str]:
        suspended = status is SocietyStatus.SUSPENDED
        return sorted(key for key in granted if PERMISSIONS[key].when_suspended or not suspended)

    everywhere = society_permissions(roles)
    return Capabilities(status, now(everywhere), now(building_permissions(roles) - everywhere))
