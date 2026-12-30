"""Who holds a permission, for modules that have to tell or choose somebody."""

import uuid
from collections.abc import Collection

from sqlalchemy import or_, select

from app.core.access import Scope
from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.modules.access.application.memberships import my_membership_id
from app.modules.access.application.policy import AppointedRoles
from app.modules.access.domain.catalogue import OFFICES, roles_with
from app.modules.access.infrastructure.tables import RoleAssignment, SocietyMembership
from app.modules.society.public import containing_nodes, nodes_below


def appointed_users(
    uow: SocietyUnitOfWork, clock: Clock, permission: str, node_id: uuid.UUID | None = None
) -> set[uuid.UUID]:
    """Accounts of those appointed to a role with this permission, for the whole society or for
    this building. Office holders come from `committee`."""
    around = (
        containing_nodes(uow.session, uow.society_id, Scope("node", node_id)) if node_id else ()
    )
    return set(
        uow.session.scalars(
            select(SocietyMembership.user_account_id)
            .join(
                RoleAssignment,
                (RoleAssignment.society_id == SocietyMembership.society_id)
                & (RoleAssignment.membership_id == SocietyMembership.id),
            )
            .where(
                SocietyMembership.society_id == uow.society_id,
                SocietyMembership.ended_at.is_(None),
                RoleAssignment.status == "active",
                RoleAssignment.role.in_(roles_with(permission) - OFFICES),
                or_(RoleAssignment.valid_until.is_(None), RoleAssignment.valid_until > clock.now()),
                or_(
                    RoleAssignment.node_id.is_(None),
                    RoleAssignment.node_id.in_([scope.id for scope in around]),
                ),
            )
        )
    )


def present_users(uow: SocietyUnitOfWork, user_ids: Collection[uuid.UUID]) -> set[uuid.UUID]:
    """Those among them who still belong to the society."""
    return set(
        uow.session.scalars(
            select(SocietyMembership.user_account_id).where(
                SocietyMembership.society_id == uow.society_id,
                SocietyMembership.user_account_id.in_(user_ids),
                SocietyMembership.ended_at.is_(None),
            )
        )
    )


def my_nodes(uow: SocietyUnitOfWork, clock: Clock, permission: str) -> set[uuid.UUID]:
    """The buildings, with all that stands in them, for which the person was given this."""
    membership_id = my_membership_id(uow)
    if membership_id is None:
        return set()
    roles = AppointedRoles(clock).roles_of(uow.session, uow.society_id, membership_id)
    return {
        node_id
        for held in roles
        if held.scope and permission in held.permissions
        for node_id in nodes_below(uow, held.scope.id)
    }
