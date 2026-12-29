"""What other modules ask about owners."""

import uuid
from collections.abc import Collection
from dataclasses import dataclass

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.records import holds_on
from app.modules.access.public import my_membership_id
from app.modules.property.application.ownership import owner_ids
from app.modules.property.application.roles import RegisterRoles
from app.modules.property.infrastructure.tables import OwnershipTenure
from app.shared.dates import india_date


@dataclass(frozen=True)
class CurrentOwnership:
    tenure_id: uuid.UUID
    owners: Collection[uuid.UUID]


def current_ownership(
    uow: SocietyUnitOfWork, clock: Clock, unit_id: uuid.UUID
) -> CurrentOwnership | None:
    tenure_id = uow.session.scalar(
        select(OwnershipTenure.id).where(
            holds_on(OwnershipTenure, uow.society_id, india_date(clock.now())),
            OwnershipTenure.unit_id == unit_id,
        )
    )
    return CurrentOwnership(tenure_id, owner_ids(uow, tenure_id)) if tenure_id else None


def owners_to_bill(
    uow: SocietyUnitOfWork, clock: Clock, unit_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, uuid.UUID]:
    """The owner to whom the society writes, for each of these flats that has one today."""
    rows = uow.session.execute(
        select(OwnershipTenure.unit_id, OwnershipTenure.primary_party_id).where(
            holds_on(OwnershipTenure, uow.society_id, india_date(clock.now())),
            OwnershipTenure.unit_id.in_(unit_ids),
        )
    )
    return {row.unit_id: row.primary_party_id for row in rows}


def my_tenures(uow: SocietyUnitOfWork, clock: Clock, permission: str) -> set[uuid.UUID]:
    """The present ownerships for which the person may do this, as owner or for an owner."""
    membership_id = my_membership_id(uow)
    if membership_id is None:
        return set()
    units = {
        role.scope.id
        for role in RegisterRoles(clock).roles_of(uow.session, uow.society_id, membership_id)
        if role.scope and role.scope.kind == "unit" and permission in role.permissions
    }
    return set(
        uow.session.scalars(
            select(OwnershipTenure.id).where(
                holds_on(OwnershipTenure, uow.society_id, india_date(clock.now())),
                OwnershipTenure.unit_id.in_(units),
            )
        )
    )
