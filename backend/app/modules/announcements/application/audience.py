"""Who is meant, looked up in the registers of today."""

import uuid
from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass
from functools import cached_property

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import FieldError, Invalid
from app.modules.access.public import RoleKey, accounts_of, appointed_accounts
from app.modules.announcements.domain.notices import (
    Audience,
    Group,
    Standing,
    meant_flats,
)
from app.modules.committee.public import parties_in_office
from app.modules.people.public import (
    all_ids_of,
    known_parties,
    logins_of,
    my_party_ids,
    represented_by,
)
from app.modules.property.public import people_of_flats
from app.modules.society.public import UnitOnDay, known_units, present_nodes, units_on
from app.shared.dates import india_date

STAFF = (RoleKey.FACILITY_MANAGER, RoleKey.SOCIETY_STAFF, RoleKey.SECURITY_GUARD)


@dataclass(frozen=True)
class Meant:
    """The flats of each person: by account, or by entry in the register for those without one."""

    with_login: dict[uuid.UUID, set[uuid.UUID]]
    without: dict[uuid.UUID, set[uuid.UUID]]


def as_stored(audience: Audience) -> dict[str, list[str]]:
    return {
        "groups": sorted(audience.groups),
        "node_ids": sorted(str(one) for one in audience.node_ids),
        "unit_ids": sorted(str(one) for one in audience.unit_ids),
    }


def from_stored(stored: dict[str, list[str]]) -> Audience:
    return Audience(
        frozenset(Group(one) for one in stored["groups"]),
        frozenset(uuid.UUID(one) for one in stored["node_ids"]),
        frozenset(uuid.UUID(one) for one in stored["unit_ids"]),
    )


def check(uow: SocietyUnitOfWork, audience: Audience) -> None:
    if problem := audience.problem():
        raise Invalid(fields=[FieldError("body.audience", problem, "Choose who gets it")])
    nodes = {node.id for node in present_nodes(uow)}
    if not (
        audience.node_ids <= nodes
        and known_units(uow, audience.unit_ids).keys() == set(audience.unit_ids)
    ):
        raise Invalid(fields=[FieldError("body.audience", "unknown_place", "Choose a flat")])


class Registers:
    """The registers of today. Each one is read once, when it is needed."""

    def __init__(self, uow: SocietyUnitOfWork, clock: Clock) -> None:
        self._uow = uow
        self._clock = clock

    @cached_property
    def units(self) -> dict[uuid.UUID, UnitOnDay]:
        return {one.id: one for one in units_on(self._uow, india_date(self._clock.now()))}

    @cached_property
    def _staff(self) -> set[uuid.UUID]:
        return appointed_accounts(self._uow, self._clock, STAFF)

    def _places(self, audience: Audience) -> set[uuid.UUID] | None:
        if not audience.limited:
            return None
        return {
            unit.id
            for unit in self.units.values()
            if unit.id in audience.unit_ids or unit.nodes & audience.node_ids
        }

    def meant(self, audience: Audience) -> Meant:
        places = self._places(audience)
        found = {
            party_id: flats
            for party_id, standing in self._standings().items()
            if (flats := meant_flats(standing, audience, places)) is not None
        }
        logins = logins_of(self._uow, self._clock, found)
        with_login: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
        without = {}
        for party_id, flats in found.items():
            for user_id in logins.get(party_id, ()):
                with_login[user_id] |= flats
            if party_id not in logins:
                without[party_id] = flats
        if Group.EVERYONE in audience.groups:
            for user_id in accounts_of(self._uow).values():
                with_login.setdefault(user_id, set())
        if Group.STAFF in audience.groups:
            for user_id in self._staff:
                with_login.setdefault(user_id, set())
        return Meant(dict(with_login), without)

    def _standings(self, only: Collection[uuid.UUID] | None = None) -> dict[uuid.UUID, Standing]:
        """By entry in the register, under the id in use now."""
        people = people_of_flats(self._uow, self._clock, only)
        office = parties_in_office(self._uow, self._clock)
        if only is not None:
            office &= set(only)
        current = known_parties(self._uow, {one.party_id for one in people} | office)
        found: dict[uuid.UUID, Standing] = defaultdict(Standing)
        for one in people:
            standing = found[current[one.party_id].id]
            if one.owns:
                standing.owns.add(one.unit_id)
            else:
                standing.lives_in.add(one.unit_id)
                if one.rents:
                    standing.rents.add(one.unit_id)
        for party_id in office:
            found[current[party_id].id].in_committee = True
        return found

    @cached_property
    def _mine(self) -> Standing:
        """Of the signed-in person, together with those for whom they act."""
        uow = self._uow
        mine = my_party_ids(uow)
        others = [
            row.represented_id
            for row in represented_by(uow.session, self._clock, uow.society_id, mine)
        ]
        ids = {*mine, *all_ids_of(uow.session, uow.society_id, others)}
        total = Standing(on_staff=uow.context.actor.user_id in self._staff)
        for standing in self._standings(ids).values() if ids else ():
            total.owns |= standing.owns
            total.lives_in |= standing.lives_in
            total.rents |= standing.rents
            total.in_committee |= standing.in_committee
        return total

    def includes_me(self, audience: Audience) -> bool:
        return meant_flats(self._mine, audience, self._places(audience)) is not None
