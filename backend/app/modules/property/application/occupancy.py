"""Who lives in a flat, from moving in to moving out, and what the household looks after itself."""

import re
import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date
from typing import cast

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import Range

from app.core.access import Scope
from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid, NotFound, PermissionDenied
from app.core.records import created, dated, end_row, get_row, holds_on, not_over, touch
from app.core.tables import DatedRow
from app.modules.identity.public import ProtectedContact
from app.modules.people.public import (
    READ_NAMES,
    NewParty,
    all_ids_of,
    insert_parties,
    require_parties,
)
from app.modules.property.application.common import audit, check_parties, refuse_own
from app.modules.property.application.grants import DELEGATE, HOUSEHOLD, VEHICLES, may_be_given
from app.modules.property.application.ownership import owner_ids
from app.modules.property.domain.register import (
    OccupancyKind,
    PoliceCheck,
    Relationship,
    UnitPower,
    VehicleKind,
)
from app.modules.property.infrastructure.tables import (
    Lease,
    Occupancy,
    Occupant,
    OwnershipTenure,
    UnitDelegation,
    Vehicle,
)
from app.modules.society.public import current_unit
from app.shared.dates import india_date

MANAGE_OCCUPANCY = "property.occupancy.manage"


class HouseholdPresent(Conflict):
    code = "property.household_present"
    title = "Somebody lives here in that time. Record their move-out first"


class OccupancyOver(Conflict):
    code = "property.occupancy_over"
    title = "This household has moved out"


class AlreadyThere(Conflict):
    code = "property.already_there"
    title = "This is recorded already"


class StillPrimary(Conflict):
    code = "property.primary_stays"
    title = "The head of the household leaves with the whole household"


class NotYoursToGive(PermissionDenied):
    code = "property.not_yours_to_give"
    title = "You cannot give this permission"


@dataclass(frozen=True)
class NewLease:
    starts: date
    ends: date
    document: str | None = None
    police_check: PoliceCheck = PoliceCheck.NOT_STARTED


@dataclass(frozen=True)
class NewOccupant:
    party_id: uuid.UUID
    relationship: Relationship


@dataclass(frozen=True)
class NewOccupancy:
    kind: OccupancyKind
    primary_party_id: uuid.UUID
    since: date | None
    until: date | None = None
    household: int = 1
    children_count: int = 0
    others: Sequence[NewOccupant] = ()
    lease: NewLease | None = None


# Moving in and out, by the office


def start_occupancy(
    uow: SocietyUnitOfWork, clock: Clock, unit_id: uuid.UUID, new: NewOccupancy
) -> Occupancy:
    """Leaves the ownership as it is."""
    uow.authorise(MANAGE_OCCUPANCY)
    current_unit(uow, unit_id, lock=True)
    check_parties(uow, {new.primary_party_id} | {one.party_id for one in new.others})
    if new.kind is OccupancyKind.OWNER:
        _require_owner(uow, clock, unit_id, new)
    row = insert_occupancy(uow, clock, unit_id, new)
    audit(
        uow,
        clock,
        "occupancy.started",
        unit_id,
        {"kind": new.kind, "since": str(new.since) if new.since else None},
    )
    return row


def _require_owner(
    uow: SocietyUnitOfWork, clock: Clock, unit_id: uuid.UUID, new: NewOccupancy
) -> None:
    day = max(new.since or date.min, india_date(clock.now()))
    tenure = uow.session.scalar(
        select(OwnershipTenure.id).where(
            holds_on(OwnershipTenure, uow.society_id, day), OwnershipTenure.unit_id == unit_id
        )
    )
    owners = owner_ids(uow, tenure) if tenure else []
    known = all_ids_of(uow.session, uow.society_id, owners)
    if new.primary_party_id not in known:
        raise Invalid(
            fields=[FieldError("body.primary_party_id", "not_an_owner", "Choose an owner")]
        )


def insert_occupancy(
    uow: SocietyUnitOfWork, clock: Clock, unit_id: uuid.UUID, new: NewOccupancy
) -> Occupancy:
    """Without a check of its own, for the register import and approved applications."""
    values = dated(uow, clock, new.since, new.until)
    overlapping = uow.session.scalar(
        select(Occupancy.id)
        .where(
            Occupancy.society_id == uow.society_id,
            Occupancy.unit_id == unit_id,
            Occupancy.household == new.household,
            Occupancy.superseded_at.is_(None),
            Occupancy.period.overlaps(values["period"]),
        )
        .limit(1)
    )
    if overlapping:
        raise HouseholdPresent
    row = Occupancy(
        **values,
        unit_id=unit_id,
        kind=new.kind,
        household=new.household,
        primary_party_id=new.primary_party_id,
        children_count=new.children_count,
    )
    uow.session.add(row)
    uow.session.flush()
    everybody = [NewOccupant(new.primary_party_id, Relationship.PRIMARY), *new.others]
    if len({one.party_id for one in everybody}) < len(everybody):
        raise AlreadyThere
    for one in everybody:
        uow.session.add(
            Occupant(
                **dated(uow, clock, new.since, new.until),
                occupancy_id=row.id,
                party_id=one.party_id,
                relationship=one.relationship,
            )
        )
    if new.lease is not None:
        uow.session.add(_lease(uow, clock, row.id, new.lease))
    uow.session.flush()
    return row


def end_occupancy(
    uow: SocietyUnitOfWork, clock: Clock, occupancy_id: uuid.UUID, day: date, reason: str
) -> Occupancy:
    """Ends what belongs to the household too. From that day nobody in it has access through it."""
    uow.authorise(MANAGE_OCCUPANCY)
    row = get_row(uow, Occupancy, occupancy_id, lock=True)
    _require_not_over(clock, row)
    refuse_own(uow, [row.primary_party_id])
    for table in (Occupant, UnitDelegation, Vehicle):
        found = uow.session.scalars(
            select(table).where(not_over(table, uow.society_id, day), table.occupancy_id == row.id)
        ).all()
        for part in cast("Sequence[DatedRow]", found):
            if part.period.lower is not None and part.period.lower > day:
                part.superseded_at = clock.now()
            else:
                end_row(clock, part, day)
    end_row(clock, row, day)
    row.end_reason = reason
    audit(uow, clock, "occupancy.ended", row.unit_id, {"on": str(day)}, reason)
    return row


def _lease(uow: SocietyUnitOfWork, clock: Clock, occupancy_id: uuid.UUID, new: NewLease) -> Lease:
    return Lease(
        **created(uow, clock),
        occupancy_id=occupancy_id,
        term=_term(new),
        document=new.document,
        police_check=new.police_check,
    )


def _term(new: NewLease) -> Range[date]:
    if new.ends <= new.starts:
        raise Invalid(fields=[FieldError("body.lease.ends", "before_start", "Choose a later day")])
    return Range(new.starts, new.ends)


def save_lease(
    uow: SocietyUnitOfWork,
    clock: Clock,
    occupancy_id: uuid.UUID,
    based_on: int | None,
    new: NewLease,
) -> Occupancy:
    """The agreement, its renewal, and how far the police check is."""
    uow.authorise(MANAGE_OCCUPANCY)
    row = get_row(uow, Occupancy, occupancy_id, lock=True)
    _require_not_over(clock, row)
    if row.kind not in (OccupancyKind.LET, OccupancyKind.COMPANY):
        raise Invalid(fields=[FieldError("body", "not_let", "This flat is not let")])
    lease = uow.session.scalar(
        select(Lease).where(Lease.society_id == uow.society_id, Lease.occupancy_id == row.id)
    )
    if lease is None:
        uow.session.add(_lease(uow, clock, row.id, new))
    else:
        touch(uow, clock, lease, based_on or 0)
        lease.term, lease.document, lease.police_check = _term(new), new.document, new.police_check
    uow.session.flush()
    audit(
        uow,
        clock,
        "lease.saved",
        row.unit_id,
        {"ends": str(new.ends), "police_check": new.police_check},
    )
    return row


# What the household does itself


def _require_not_over(clock: Clock, row: DatedRow) -> None:
    until = row.period.upper
    if row.superseded_at is not None or (until is not None and until <= india_date(clock.now())):
        raise OccupancyOver


def _of_household(
    uow: SocietyUnitOfWork, clock: Clock, permission: str, occupancy_id: uuid.UUID
) -> Occupancy:
    uow.authorise(permission, Scope("occupancy", occupancy_id))
    row = get_row(uow, Occupancy, occupancy_id, lock=True)
    _require_not_over(clock, row)
    return row


def _part[R: (Occupant, UnitDelegation, Vehicle)](
    uow: SocietyUnitOfWork, table: type[R], row_id: uuid.UUID, permission: str
) -> R:
    """Something of a household. Who may touch it depends on the household, so that is looked up
    first. An unknown one is refused like a foreign one."""
    row = uow.session.scalar(
        select(table)
        .where(table.society_id == uow.society_id, table.id == row_id)
        .with_for_update()
    )
    uow.authorise(permission, Scope("occupancy", row.occupancy_id if row else row_id))
    if row is None or row.superseded_at is not None:
        raise NotFound
    return row


@dataclass(frozen=True)
class NewPersonAtHome:
    """Somebody whom the household adds by name."""

    display_name: str
    contacts: Collection[ProtectedContact] = ()


def add_occupant(
    uow: SocietyUnitOfWork,
    clock: Clock,
    occupancy_id: uuid.UUID,
    who: uuid.UUID | NewPersonAtHome,
    relationship: Relationship,
) -> None:
    row = _of_household(uow, clock, HOUSEHOLD, occupancy_id)
    if isinstance(who, NewPersonAtHome):
        party_id = insert_parties(
            uow, clock, [NewParty(who.display_name, contacts=tuple(who.contacts))]
        )[0].id
    else:
        # Choosing from the register would let a resident find out who is in it.
        uow.authorise(READ_NAMES)
        party_id = who
        require_parties(uow, [party_id])
    today = india_date(clock.now())
    same = all_ids_of(uow.session, uow.society_id, [party_id])
    if uow.session.scalar(
        select(Occupant.id).where(
            not_over(Occupant, uow.society_id, today),
            Occupant.occupancy_id == row.id,
            Occupant.party_id.in_(same),
        )
    ):
        raise AlreadyThere
    start = max(row.period.lower or date.min, today)
    uow.session.add(
        Occupant(
            **dated(uow, clock, start, row.period.upper),
            occupancy_id=row.id,
            party_id=party_id,
            relationship=relationship,
        )
    )
    audit(uow, clock, "occupant.added", row.unit_id, {"relationship": relationship})


def remove_occupant(uow: SocietyUnitOfWork, clock: Clock, occupant_id: uuid.UUID) -> None:
    occupant = _part(uow, Occupant, occupant_id, HOUSEHOLD)
    _require_not_over(clock, occupant)
    if occupant.relationship == Relationship.PRIMARY:
        raise StillPrimary
    today = india_date(clock.now())
    row = get_row(uow, Occupancy, occupant.occupancy_id)
    for given in uow.session.scalars(
        select(UnitDelegation).where(
            not_over(UnitDelegation, uow.society_id, today),
            UnitDelegation.occupancy_id == row.id,
            UnitDelegation.party_id == occupant.party_id,
        )
    ).all():
        end_row(clock, given, today)
    if occupant.period.lower is not None and occupant.period.lower > today:
        occupant.superseded_at = clock.now()
    else:
        end_row(clock, occupant, today)
    audit(uow, clock, "occupant.removed", row.unit_id)


def count_children(
    uow: SocietyUnitOfWork, clock: Clock, occupancy_id: uuid.UUID, children: int
) -> None:
    row = _of_household(uow, clock, HOUSEHOLD, occupancy_id)
    row.children_count = children
    audit(uow, clock, "household.updated", row.unit_id)


def add_vehicle(
    uow: SocietyUnitOfWork,
    clock: Clock,
    occupancy_id: uuid.UUID,
    kind: VehicleKind,
    registration_number: str,
) -> None:
    row = _of_household(uow, clock, VEHICLES, occupancy_id)
    number = re.sub(r"[^A-Z0-9]", "", registration_number.upper())
    if len(number) < 4:
        raise Invalid(
            fields=[FieldError("body.registration_number", "too_short", "Enter the whole number")]
        )
    today = india_date(clock.now())
    uow.lock(f"vehicle:{number}")
    if uow.session.scalar(
        select(Vehicle.id).where(
            not_over(Vehicle, uow.society_id, today), Vehicle.registration_number == number
        )
    ):
        raise AlreadyThere
    start = max(row.period.lower or date.min, today)
    uow.session.add(
        Vehicle(
            **dated(uow, clock, start, row.period.upper),
            occupancy_id=row.id,
            kind=kind,
            registration_number=number,
        )
    )
    audit(uow, clock, "vehicle.added", row.unit_id)


def remove_vehicle(uow: SocietyUnitOfWork, clock: Clock, vehicle_id: uuid.UUID) -> None:
    vehicle = _part(uow, Vehicle, vehicle_id, VEHICLES)
    _require_not_over(clock, vehicle)
    today = india_date(clock.now())
    end_row(clock, vehicle, max(vehicle.period.lower or date.min, today))
    audit(uow, clock, "vehicle.removed", get_row(uow, Occupancy, vehicle.occupancy_id).unit_id)


# Permissions from an owner to a tenant, and from the head of a household to the others


def give_power(
    uow: SocietyUnitOfWork,
    clock: Clock,
    occupancy_id: uuid.UUID,
    party_id: uuid.UUID,
    power: UnitPower,
) -> None:
    row = uow.session.scalar(
        select(Occupancy)
        .where(Occupancy.society_id == uow.society_id, Occupancy.id == occupancy_id)
        .with_for_update()
    )
    to_primary = row is not None and party_id == row.primary_party_id
    uow.authorise(DELEGATE, _giver(row, occupancy_id, to_primary=to_primary))
    if row is None:
        raise NotFound
    _require_not_over(clock, row)
    if power not in may_be_given(OccupancyKind(row.kind), to_primary=to_primary):
        raise NotYoursToGive
    today = india_date(clock.now())
    if not uow.session.scalar(
        select(Occupant.id).where(
            not_over(Occupant, uow.society_id, today),
            Occupant.occupancy_id == row.id,
            Occupant.party_id == party_id,
        )
    ):
        raise NotFound
    if uow.session.scalar(
        select(UnitDelegation.id).where(
            not_over(UnitDelegation, uow.society_id, today),
            UnitDelegation.occupancy_id == row.id,
            UnitDelegation.party_id == party_id,
            UnitDelegation.power == power,
        )
    ):
        raise AlreadyThere
    start = max(row.period.lower or date.min, today)
    uow.session.add(
        UnitDelegation(
            **dated(uow, clock, start, row.period.upper),
            occupancy_id=row.id,
            party_id=party_id,
            power=power,
        )
    )
    audit(uow, clock, "delegation.given", row.unit_id, {"power": power})


def _giver(row: Occupancy | None, asked: uuid.UUID, *, to_primary: bool) -> Scope:
    """What a tenant gets comes from the owner. What the family gets comes from its head."""
    if row is not None and to_primary:
        return Scope("unit", row.unit_id)
    return Scope("occupancy", asked)


def take_power(uow: SocietyUnitOfWork, clock: Clock, delegation_id: uuid.UUID) -> None:
    given = uow.session.scalar(
        select(UnitDelegation)
        .where(UnitDelegation.society_id == uow.society_id, UnitDelegation.id == delegation_id)
        .with_for_update()
    )
    row = get_row(uow, Occupancy, given.occupancy_id) if given else None
    to_primary = bool(given and row and given.party_id == row.primary_party_id)
    asked = given.occupancy_id if given else delegation_id
    uow.authorise(DELEGATE, _giver(row, asked, to_primary=to_primary))
    if given is None or row is None:
        raise NotFound
    _require_not_over(clock, given)
    today = india_date(clock.now())
    end_row(clock, given, max(given.period.lower or date.min, today))
    audit(uow, clock, "delegation.ended", row.unit_id, {"power": given.power})
