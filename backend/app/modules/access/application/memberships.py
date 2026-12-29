"""What other modules need to know about memberships."""

import uuid
from collections.abc import Collection

from sqlalchemy import select

from app.core.database import SocietyUnitOfWork
from app.modules.access.application.policy import find_membership
from app.modules.access.infrastructure.tables import SocietyMembership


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
