"""What an owner or a resident sees: their own flats, today.

Nothing here comes from before their own time. A new tenant does not learn who lived there before,
and an owner sees who the tenant is but not their household, vehicles or guests.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.records import holds_on
from app.modules.access.public import HeldRole, my_membership_id
from app.modules.people.public import KnownParty, known_parties, my_party_ids
from app.modules.property.application.register import (
    Household,
    households,
    parking_of,
    shares_of,
)
from app.modules.property.application.roles import RegisterRoles
from app.modules.property.infrastructure.tables import (
    Occupancy,
    OwnershipShare,
    OwnershipTenure,
)
from app.modules.society.public import KnownUnit, known_units, present_nodes
from app.shared.dates import india_date

READ_HOMES = "property.home.read"


@dataclass(frozen=True)
class Owned:
    tenure: OwnershipTenure
    shares: list[OwnershipShare]


@dataclass
class Home:
    unit: KnownUnit
    building: str | None
    # Set when the person sees this flat for somebody else, for example their company.
    acting_for: uuid.UUID | None = None
    owned: Owned | None = None
    household: Household | None = None
    # For an owner who does not live there: who does, the agreement, and what the owner allowed.
    let_to: Household | None = None
    parking: list[str] = field(default_factory=list)
    may_as_owner: frozenset[str] = frozenset()
    may_at_home: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Homes:
    items: list[Home]
    people: dict[uuid.UUID, KnownParty]
    mine: frozenset[uuid.UUID]


def list_homes(uow: SocietyUnitOfWork, clock: Clock) -> Homes:
    uow.authorise(READ_HOMES)
    membership_id = my_membership_id(uow)
    if membership_id is None:
        return Homes([], {}, frozenset())
    today = india_date(clock.now())
    roles = RegisterRoles(clock).roles_of(uow.session, uow.society_id, membership_id)
    unit_ids = {role.scope.id for role in roles if role.scope and role.scope.kind == "unit"}
    home_ids = {role.scope.id for role in roles if role.scope and role.scope.kind == "occupancy"}
    tenures = uow.session.scalars(
        select(OwnershipTenure).where(
            holds_on(OwnershipTenure, uow.society_id, today), OwnershipTenure.unit_id.in_(unit_ids)
        )
    ).all()
    lived_in = uow.session.scalars(
        select(Occupancy).where(
            holds_on(Occupancy, uow.society_id, today),
            Occupancy.id.in_(home_ids) | Occupancy.unit_id.in_(unit_ids),
        )
    ).all()
    present = {home.occupancy.id: _today(home, today) for home in households(uow, lived_in)}
    units = known_units(uow, unit_ids | {row.unit_id for row in lived_in})
    buildings = {node.id: node.name for node in present_nodes(uow)}
    shares = shares_of(uow, [tenure.id for tenure in tenures])
    found: dict[tuple[uuid.UUID, uuid.UUID | None], Home] = {}

    def home(unit_id: uuid.UUID, role: HeldRole) -> Home:
        key = (unit_id, role.acting_for)
        if key not in found:
            unit = units[unit_id]
            building = buildings.get(unit.node_id) if unit.node_id else None
            found[key] = Home(unit, building, role.acting_for)
        return found[key]

    for role in roles:
        if role.scope is None:
            continue
        if role.scope.kind == "unit":
            entry = home(role.scope.id, role)
            tenure = next(row for row in tenures if row.unit_id == role.scope.id)
            entry.owned = Owned(tenure, shares[tenure.id])
            entry.may_as_owner = role.permissions
            entry.let_to = next(
                (
                    _for_owner(present[row.id])
                    for row in lived_in
                    if row.unit_id == role.scope.id and row.id not in home_ids
                ),
                None,
            )
        else:
            household = present[role.scope.id]
            entry = home(household.occupancy.unit_id, role)
            entry.household = household
            entry.may_at_home = role.permissions
    parking = parking_of(uow, clock, units)
    for entry in found.values():
        entry.parking = parking.get(entry.unit.id, [])
    return Homes(
        sorted(found.values(), key=lambda entry: entry.unit.sort_key),
        known_parties(uow, _people(found.values())),
        frozenset(my_party_ids(uow)),
    )


def _today(home: Household, today: date) -> Household:
    """Only those who live there now, and what they have now."""

    def present(until: date | None) -> bool:
        return until is None or until > today

    return Household(
        home.occupancy,
        home.lease,
        [row for row in home.occupants if present(row.period.upper)],
        [row for row in home.vehicles if present(row.period.upper)],
        [row for row in home.delegations if present(row.period.upper)],
    )


def _for_owner(home: Household) -> Household:
    tenant = home.occupancy.primary_party_id
    given = [row for row in home.delegations if row.party_id == tenant]
    return Household(home.occupancy, home.lease, delegations=given)


def _people(homes: Iterable[Home]) -> set[uuid.UUID]:
    ids: set[uuid.UUID] = set()
    for home in homes:
        if home.acting_for:
            ids.add(home.acting_for)
        if home.owned:
            ids |= {share.party_id for share in home.owned.shares}
        if home.let_to:
            ids.add(home.let_to.occupancy.primary_party_id)
        if home.household:
            ids |= {row.party_id for row in home.household.occupants}
    return ids
