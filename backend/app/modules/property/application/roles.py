"""Roles that follow from the register. Nobody assigns them, and they end with their reason."""

import uuid
from collections.abc import Collection, Iterable, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.access import Scope
from app.core.clock import Clock
from app.core.records import holds_on
from app.modules.access.public import HeldRole, RoleKey
from app.modules.people.public import Power, all_ids_of, party_ids_of, represented_by
from app.modules.property.application.grants import AT_HOME, OF_POWER, OF_TENANT, allowed_by
from app.modules.property.domain.register import OccupancyKind
from app.modules.property.infrastructure.tables import (
    Occupancy,
    Occupant,
    OwnershipShare,
    OwnershipTenure,
    UnitDelegation,
)
from app.shared.dates import india_date


class RegisterRoles:
    """Implements `access.RoleSource` for owners, residents, delegations and representatives."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock

    def roles_of(
        self, session: Session, society_id: uuid.UUID, membership_id: uuid.UUID
    ) -> Sequence[HeldRole]:
        mine = party_ids_of(session, society_id, membership_id)
        if not mine:
            return []
        roles = list(self._of(session, society_id, mine))
        for right in represented_by(session, self._clock, society_id, mine):
            allowed = frozenset[str]().union(*(OF_POWER[Power(power)] for power in right.powers))
            others = all_ids_of(session, society_id, [right.represented_id])
            roles += [
                HeldRole(
                    held.role,
                    held.scope,
                    held.permissions & allowed,
                    acting_for=right.represented_id,
                )
                for held in self._of(session, society_id, others)
            ]
        return roles

    def _of(
        self, session: Session, society_id: uuid.UUID, parties: Collection[uuid.UUID]
    ) -> Iterable[HeldRole]:
        today = india_date(self._clock.now())
        owned = session.scalars(
            select(OwnershipTenure.unit_id)
            .join(
                OwnershipShare,
                (OwnershipShare.society_id == OwnershipTenure.society_id)
                & (OwnershipShare.tenure_id == OwnershipTenure.id),
            )
            .where(
                holds_on(OwnershipTenure, society_id, today), OwnershipShare.party_id.in_(parties)
            )
            .distinct()
        )
        for unit_id in owned:
            yield HeldRole(RoleKey.OWNER, Scope("unit", unit_id))

        given: dict[uuid.UUID, set[str]] = {}
        for occupancy_id, power in session.execute(
            select(UnitDelegation.occupancy_id, UnitDelegation.power).where(
                holds_on(UnitDelegation, society_id, today), UnitDelegation.party_id.in_(parties)
            )
        ):
            given.setdefault(occupancy_id, set()).add(power)
        homes = session.execute(
            select(Occupancy.id, Occupancy.kind, Occupancy.primary_party_id)
            .join(
                Occupant,
                (Occupant.society_id == Occupancy.society_id)
                & (Occupant.occupancy_id == Occupancy.id),
            )
            .where(
                holds_on(Occupancy, society_id, today),
                holds_on(Occupant, society_id, today),
                Occupant.party_id.in_(parties),
            )
            .distinct()
        )
        for home in homes:
            scope, allowed = Scope("occupancy", home.id), allowed_by(given.get(home.id, ()))
            if home.primary_party_id not in parties:
                yield HeldRole(RoleKey.FAMILY_MEMBER, scope, AT_HOME | allowed)
            elif home.kind == OccupancyKind.OWNER:
                yield HeldRole(RoleKey.OWNER, scope)
            else:
                yield HeldRole(RoleKey.TENANT, scope, OF_TENANT | allowed)
