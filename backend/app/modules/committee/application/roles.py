"""An office gives its role from its first day to its last, and nothing else does."""

import uuid
from collections.abc import Collection, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.records import holds_on
from app.modules.access.public import HeldRole, RoleKey
from app.modules.committee.infrastructure.tables import OfficeHolding
from app.modules.people.public import accounts_of_parties, party_ids_of
from app.shared.dates import india_date


def parties_in_office(uow: SocietyUnitOfWork, clock: Clock) -> set[uuid.UUID]:
    """The whole committee of today, as entries in the register of people."""
    return set(
        uow.session.scalars(
            select(OfficeHolding.party_id).where(
                holds_on(OfficeHolding, uow.society_id, india_date(clock.now())),
                OfficeHolding.status == "approved",
            )
        )
    )


class OfficeRoles:
    """Implements `access.RoleSource`."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock

    def roles_of(
        self, session: Session, society_id: uuid.UUID, membership_id: uuid.UUID
    ) -> Sequence[HeldRole]:
        offices = session.scalars(
            select(OfficeHolding.office)
            .where(
                holds_on(OfficeHolding, society_id, india_date(self._clock.now())),
                OfficeHolding.status == "approved",
                OfficeHolding.party_id.in_(party_ids_of(session, society_id, membership_id)),
            )
            .distinct()
        )
        return [HeldRole(RoleKey(office)) for office in offices]


def office_holders(
    uow: SocietyUnitOfWork, clock: Clock, offices: Collection[str]
) -> set[uuid.UUID]:
    """The accounts of those who hold one of these offices today."""
    parties = uow.session.scalars(
        select(OfficeHolding.party_id).where(
            holds_on(OfficeHolding, uow.society_id, india_date(clock.now())),
            OfficeHolding.status == "approved",
            OfficeHolding.office.in_(offices),
        )
    ).all()
    return accounts_of_parties(uow, parties)
