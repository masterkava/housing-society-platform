"""What other modules ask about owners."""

import uuid
from collections import Counter, defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.records import holds_on
from app.modules.access.public import my_membership_id
from app.modules.property.application.ownership import owner_ids
from app.modules.property.application.roles import RegisterRoles
from app.modules.property.infrastructure.tables import (
    Occupancy,
    Occupant,
    OwnershipShare,
    OwnershipTenure,
    ParkingAllotment,
    ParkingSlot,
    Vehicle,
)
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


def _my_scopes(uow: SocietyUnitOfWork, clock: Clock, permission: str, kind: str) -> set[uuid.UUID]:
    membership_id = my_membership_id(uow)
    if membership_id is None:
        return set()
    return {
        role.scope.id
        for role in RegisterRoles(clock).roles_of(uow.session, uow.society_id, membership_id)
        if role.scope and role.scope.kind == kind and permission in role.permissions
    }


def my_occupancies(uow: SocietyUnitOfWork, clock: Clock, permission: str) -> set[uuid.UUID]:
    """The present households for which the person may do this."""
    return _my_scopes(uow, clock, permission, "occupancy")


@dataclass(frozen=True)
class Stake:
    """Why a flat is somebody's: they live there, or they own it."""

    occupancy_id: uuid.UUID | None = None
    tenure_id: uuid.UUID | None = None


def my_stake_in(
    uow: SocietyUnitOfWork, clock: Clock, permission: str, unit_id: uuid.UUID
) -> Stake | None:
    """Living there comes first. None if the person may not do this for the flat."""
    homes = my_occupancies(uow, clock, permission)
    occupancy_id = uow.session.scalar(
        select(Occupancy.id)
        .where(
            Occupancy.society_id == uow.society_id,
            Occupancy.unit_id == unit_id,
            Occupancy.id.in_(homes),
        )
        .order_by(Occupancy.household)
        .limit(1)
    )
    if occupancy_id is not None:
        return Stake(occupancy_id=occupancy_id)
    tenure_id = uow.session.scalar(
        select(OwnershipTenure.id).where(
            OwnershipTenure.society_id == uow.society_id,
            OwnershipTenure.unit_id == unit_id,
            OwnershipTenure.id.in_(my_tenures(uow, clock, permission)),
        )
    )
    return Stake(tenure_id=tenure_id) if tenure_id else None


def residents_of(uow: SocietyUnitOfWork, clock: Clock, occupancy_id: uuid.UUID) -> set[uuid.UUID]:
    """The adults of a household today, if it still lives there."""
    today = india_date(clock.now())
    return set(
        uow.session.scalars(
            select(Occupant.party_id)
            .join(
                Occupancy,
                (Occupancy.society_id == Occupant.society_id)
                & (Occupancy.id == Occupant.occupancy_id),
            )
            .where(
                holds_on(Occupant, uow.society_id, today),
                holds_on(Occupancy, uow.society_id, today),
                Occupancy.id == occupancy_id,
            )
        )
    )


def current_occupancy(uow: SocietyUnitOfWork, clock: Clock, unit_id: uuid.UUID) -> uuid.UUID | None:
    """The household that lives in the flat today, the first one if there are several."""
    return uow.session.scalar(
        select(Occupancy.id)
        .where(
            holds_on(Occupancy, uow.society_id, india_date(clock.now())),
            Occupancy.unit_id == unit_id,
        )
        .order_by(Occupancy.household)
        .limit(1)
    )


def my_tenures(uow: SocietyUnitOfWork, clock: Clock, permission: str) -> set[uuid.UUID]:
    """The present ownerships for which the person may do this, as owner or for an owner."""
    units = _my_scopes(uow, clock, permission, "unit")
    return set(
        uow.session.scalars(
            select(OwnershipTenure.id).where(
                holds_on(OwnershipTenure, uow.society_id, india_date(clock.now())),
                OwnershipTenure.unit_id.in_(units),
            )
        )
    )


@dataclass(frozen=True)
class HouseholdNow:
    """Who lives in a flat today. `host` is the main person."""

    occupancy_id: uuid.UUID
    unit_id: uuid.UUID
    host: uuid.UUID
    people: frozenset[uuid.UUID]


def households_now(
    uow: SocietyUnitOfWork,
    clock: Clock,
    *,
    unit_ids: Collection[uuid.UUID] = (),
    occupancy_ids: Collection[uuid.UUID] = (),
) -> list[HouseholdNow]:
    """Of these flats, and those among these households that have not moved out."""
    today = india_date(clock.now())
    rows = uow.session.execute(
        select(Occupancy.id, Occupancy.unit_id, Occupancy.primary_party_id)
        .where(
            holds_on(Occupancy, uow.society_id, today),
            Occupancy.unit_id.in_(unit_ids) | Occupancy.id.in_(occupancy_ids),
        )
        .order_by(Occupancy.unit_id, Occupancy.household)
    ).all()
    people = defaultdict(set)
    for occupancy_id, party_id in uow.session.execute(
        select(Occupant.occupancy_id, Occupant.party_id).where(
            holds_on(Occupant, uow.society_id, today),
            Occupant.occupancy_id.in_([row.id for row in rows]),
        )
    ):
        people[occupancy_id].add(party_id)
    return [
        HouseholdNow(row.id, row.unit_id, row.primary_party_id, frozenset(people[row.id]))
        for row in rows
    ]


@dataclass(frozen=True)
class Tenure:
    """Who owned a flat together, and for how long. `until` is the first day after it."""

    id: uuid.UUID
    unit_id: uuid.UUID
    since: date | None
    until: date | None
    primary_party_id: uuid.UUID
    owners: frozenset[uuid.UUID]


def ownership_on(
    uow: SocietyUnitOfWork, day: date, unit_ids: Collection[uuid.UUID] | None = None
) -> dict[uuid.UUID, Tenure]:
    """By flat. Left out are flats that nobody owned on that day."""
    query = select(OwnershipTenure).where(holds_on(OwnershipTenure, uow.society_id, day))
    if unit_ids is not None:
        query = query.where(OwnershipTenure.unit_id.in_(unit_ids))
    return {one.unit_id: one for one in _tenures(uow, uow.session.scalars(query).all())}


def tenures_by_id(uow: SocietyUnitOfWork, ids: Collection[uuid.UUID]) -> dict[uuid.UUID, Tenure]:
    rows = uow.session.scalars(
        select(OwnershipTenure).where(
            OwnershipTenure.society_id == uow.society_id, OwnershipTenure.id.in_(ids)
        )
    ).all()
    return {one.id: one for one in _tenures(uow, rows)}


def tenures_of(uow: SocietyUnitOfWork, party_ids: Collection[uuid.UUID]) -> list[Tenure]:
    """Every flat that one of them owned at any time."""
    rows = uow.session.scalars(
        select(OwnershipTenure).where(
            OwnershipTenure.society_id == uow.society_id,
            OwnershipTenure.superseded_at.is_(None),
            OwnershipTenure.id.in_(
                select(OwnershipShare.tenure_id).where(
                    OwnershipShare.society_id == uow.society_id,
                    OwnershipShare.party_id.in_(party_ids),
                )
            ),
        )
    ).all()
    return _tenures(uow, rows)


def _tenures(uow: SocietyUnitOfWork, rows: Collection[OwnershipTenure]) -> list[Tenure]:
    owners = defaultdict(set)
    for tenure_id, party_id in uow.session.execute(
        select(OwnershipShare.tenure_id, OwnershipShare.party_id).where(
            OwnershipShare.society_id == uow.society_id,
            OwnershipShare.tenure_id.in_([row.id for row in rows]),
        )
    ):
        owners[tenure_id].add(party_id)
    return [
        Tenure(
            row.id,
            row.unit_id,
            row.period.lower,
            row.period.upper,
            row.primary_party_id,
            frozenset(owners[row.id]),
        )
        for row in rows
    ]


@dataclass(frozen=True)
class InFlat:
    """Somebody who owns a flat, or lives in one. An owner who lives there has two of them."""

    party_id: uuid.UUID
    unit_id: uuid.UUID
    owns: bool
    # Lives in a flat that was let to them, or to somebody in the household.
    rents: bool = False


def people_of_flats(
    uow: SocietyUnitOfWork, clock: Clock, party_ids: Collection[uuid.UUID] | None = None
) -> list[InFlat]:
    """Everybody who owns or lives in a flat today, or only these people."""
    today = india_date(clock.now())
    owners = (
        select(OwnershipShare.party_id, OwnershipTenure.unit_id)
        .join(
            OwnershipTenure,
            (OwnershipTenure.society_id == OwnershipShare.society_id)
            & (OwnershipTenure.id == OwnershipShare.tenure_id),
        )
        .where(holds_on(OwnershipTenure, uow.society_id, today))
    )
    residents = (
        select(Occupant.party_id, Occupancy.unit_id, Occupancy.kind)
        .join(
            Occupancy,
            (Occupancy.society_id == Occupant.society_id) & (Occupancy.id == Occupant.occupancy_id),
        )
        .where(
            holds_on(Occupancy, uow.society_id, today), holds_on(Occupant, uow.society_id, today)
        )
    )
    if party_ids is not None:
        owners = owners.where(OwnershipShare.party_id.in_(party_ids))
        residents = residents.where(Occupant.party_id.in_(party_ids))
    return [
        *(InFlat(row.party_id, row.unit_id, owns=True) for row in uow.session.execute(owners)),
        *(
            InFlat(row.party_id, row.unit_id, owns=False, rents=row.kind in _LET)
            for row in uow.session.execute(residents)
        ),
    ]


# Used by somebody who does not own it.
_LET = ("let", "company")


@dataclass(frozen=True)
class UseOnDay:
    # `owner_occupied`, `let` or `vacant`.
    occupancy: str
    counts: Mapping[str, int]


def use_on(uow: SocietyUnitOfWork, day: date) -> Mapping[uuid.UUID, UseOnDay]:
    """How each flat was used on that day. A flat without anything is vacant."""
    kinds = defaultdict(set)
    for unit_id, occupancy in uow.session.execute(
        select(Occupancy.unit_id, Occupancy.kind).where(holds_on(Occupancy, uow.society_id, day))
    ):
        kinds[unit_id].add(occupancy)
    counts: dict[uuid.UUID, Counter[str]] = defaultdict(Counter)
    for unit_id, slot in uow.session.execute(
        select(ParkingAllotment.unit_id, ParkingSlot.kind)
        .join(
            ParkingSlot,
            (ParkingSlot.society_id == ParkingAllotment.society_id)
            & (ParkingSlot.id == ParkingAllotment.slot_id),
        )
        .where(holds_on(ParkingAllotment, uow.society_id, day))
    ):
        counts[unit_id]["parking_slots"] += 1
        counts[unit_id]["open_parking" if slot == "open" else "covered_parking"] += 1
    for unit_id, vehicle in uow.session.execute(
        select(Occupancy.unit_id, Vehicle.kind)
        .join(
            Vehicle,
            (Vehicle.society_id == Occupancy.society_id) & (Vehicle.occupancy_id == Occupancy.id),
        )
        .where(holds_on(Occupancy, uow.society_id, day), holds_on(Vehicle, uow.society_id, day))
    ):
        if vehicle in ("car", "two_wheeler"):
            counts[unit_id][f"{vehicle}s"] += 1
    return {
        unit_id: UseOnDay(_use_of(kinds[unit_id]), counts[unit_id])
        for unit_id in kinds.keys() | counts.keys()
    }


def _use_of(kinds: Collection[str]) -> str:
    """A caretaker keeps a flat for its owner, and does not make it a let one."""
    if "let" in kinds or "company" in kinds:
        return "let"
    return "owner_occupied" if "owner" in kinds else "vacant"
