import uuid
from collections.abc import Sequence
from typing import Protocol

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.access import Scope
from app.core.clock import Clock
from app.core.context import SocietyContext
from app.core.errors import Conflict, DomainError, PermissionDenied
from app.core.logging import get_logger
from app.modules.access.domain.catalogue import OFFICES, PERMISSIONS, RoleKey
from app.modules.access.domain.decision import HeldRole, allows
from app.modules.access.infrastructure.tables import RoleAssignment, SocietyMembership
from app.modules.platform.public import SocietyStatus, read_status
from app.modules.society.public import containing_nodes

log = get_logger(__name__)


class SocietySuspended(Conflict):
    code = "society.suspended"
    title = "This is not possible while the society is suspended"


class SocietyClosed(Conflict):
    code = "society.closed"
    title = "This society is closed"


class RoleSource(Protocol):
    """Where roles come from. Appointments are one source. The property, people and committee
    modules add owners, tenants, representatives, delegations and office holders.

    A source reads current facts, so a role ends at the moment its reason ends.
    """

    def roles_of(
        self, session: Session, society_id: uuid.UUID, membership_id: uuid.UUID
    ) -> Sequence[HeldRole]: ...


class AppointedRoles:
    """Offices are not among them. They come from the committee's register."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock

    def roles_of(
        self, session: Session, society_id: uuid.UUID, membership_id: uuid.UUID
    ) -> Sequence[HeldRole]:
        rows = session.scalars(
            select(RoleAssignment).where(
                RoleAssignment.society_id == society_id,
                RoleAssignment.membership_id == membership_id,
                RoleAssignment.status == "active",
                RoleAssignment.role.not_in(OFFICES),
                or_(
                    RoleAssignment.valid_until.is_(None),
                    RoleAssignment.valid_until > self._clock.now(),
                ),
            )
        )
        return [
            HeldRole(RoleKey(row.role), Scope("node", row.node_id) if row.node_id else None)
            for row in rows
        ]


def find_membership(
    session: Session, user_id: uuid.UUID, society_id: uuid.UUID
) -> SocietyMembership | None:
    return session.scalar(
        select(SocietyMembership).where(
            SocietyMembership.society_id == society_id,
            SocietyMembership.user_account_id == user_id,
            SocietyMembership.ended_at.is_(None),
        )
    )


class AccessControl:
    """Implements the kernel's `AccessPolicy`. Nothing is cached, so a change counts at once."""

    def __init__(self, sources: Sequence[RoleSource]) -> None:
        self._sources = sources

    def has_active_membership(
        self, session: Session, user_id: uuid.UUID, society_id: uuid.UUID
    ) -> bool:
        return find_membership(session, user_id, society_id) is not None

    def refusal(
        self, session: Session, context: SocietyContext, permission: str, target: Scope | None
    ) -> DomainError | None:
        known = PERMISSIONS.get(permission)
        if known is None:
            log.error("unknown_permission", permission=permission)
            return PermissionDenied()
        roles = self.roles_of(session, context)
        around: frozenset[Scope] = frozenset()
        if target and any(held.scope and held.scope.kind == "node" for held in roles):
            around = containing_nodes(session, context.society_id, target)
        if not allows(roles, permission, target, around):
            return PermissionDenied()
        status = read_status(session, context.society_id)
        if status is None or status is SocietyStatus.CLOSED:
            return SocietyClosed()
        if status is SocietyStatus.SUSPENDED and not known.when_suspended:
            return SocietySuspended()
        return None

    def roles_of(self, session: Session, context: SocietyContext) -> list[HeldRole]:
        user_id = context.actor.user_id
        membership = user_id and find_membership(session, user_id, context.society_id)
        if not membership:
            return []
        return [
            held
            for source in self._sources
            for held in source.roles_of(session, context.society_id, membership.id)
        ]
