"""What other modules need to know about memberships."""

import uuid
from collections.abc import Collection

from sqlalchemy import or_, select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.modules.access.application.policy import find_membership
from app.modules.access.domain.catalogue import RoleKey
from app.modules.access.infrastructure.tables import RoleAssignment, SocietyMembership


def my_membership_id(uow: SocietyUnitOfWork) -> uuid.UUID | None:
    """Of the acting person. None for the system."""
    user_id = uow.context.actor.user_id
    membership = find_membership(uow.session, user_id, uow.society_id) if user_id else None
    return membership.id if membership else None


def open_membership_ids(uow: SocietyUnitOfWork, ids: Collection[uuid.UUID]) -> set[uuid.UUID]:
    """Those among them that have not ended."""
    return set(
        uow.session.scalars(
            select(SocietyMembership.id).where(
                SocietyMembership.society_id == uow.society_id,
                SocietyMembership.id.in_(ids),
                SocietyMembership.ended_at.is_(None),
            )
        )
    )


def accounts_of(
    uow: SocietyUnitOfWork, ids: Collection[uuid.UUID] | None = None
) -> dict[uuid.UUID, uuid.UUID]:
    """The accounts of these members, or of all, by membership. Without those that have ended."""
    query = select(SocietyMembership.id, SocietyMembership.user_account_id).where(
        SocietyMembership.society_id == uow.society_id, SocietyMembership.ended_at.is_(None)
    )
    if ids is not None:
        query = query.where(SocietyMembership.id.in_(ids))
    return {row.id: row.user_account_id for row in uow.session.execute(query)}


def appointed_accounts(
    uow: SocietyUnitOfWork, clock: Clock, roles: Collection[RoleKey]
) -> set[uuid.UUID]:
    """The accounts of those who are appointed to one of these roles now, also for one building."""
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
                RoleAssignment.role.in_(roles),
                or_(
                    RoleAssignment.valid_until.is_(None),
                    RoleAssignment.valid_until > clock.now(),
                ),
            )
        )
    )


def names_of(
    uow: SocietyUnitOfWork, user_ids: Collection[uuid.UUID | None]
) -> dict[uuid.UUID, str]:
    """How the society calls these users. Also those who have left, because they still prepared
    and approved what they did."""
    rows = uow.session.execute(
        select(SocietyMembership.user_account_id, SocietyMembership.display_name)
        .where(
            SocietyMembership.society_id == uow.society_id,
            SocietyMembership.user_account_id.in_({one for one in user_ids if one}),
        )
        .order_by(SocietyMembership.started_at)
    )
    return {row.user_account_id: row.display_name for row in rows}
