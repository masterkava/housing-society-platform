"""Reading the register: one flat with its whole history, the list of flats, and the counts."""

import uuid
from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import func, select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, NotFound
from app.core.records import holds_on, not_over
from app.core.tables import DatedRow
from app.modules.people.public import KnownParty, known_parties
from app.modules.property.application.common import READ_REGISTER, audit
from app.modules.property.application.members import READ_MEMBERS
from app.modules.property.domain.register import OccupancyKind, RegisterPart
from app.modules.property.infrastructure.tables import (
    Lease,
    MemberRecord,
    Occupancy,
    Occupant,
    OwnershipShare,
    OwnershipTenure,
    ParkingAllotment,
    ParkingSlot,
    RegisterConfirmation,
    ShareCertificate,
    ShareCertificateHolder,
    UnitDelegation,
    Vehicle,
)
from app.modules.society.public import (
    MANAGE_STRUCTURE,
    KnownUnit,
    UnitFilter,
    current_unit,
    end_unit,
    find_units,
    known_units,
)
from app.shared.dates import india_date
from app.shared.identifiers import new_id
from app.shared.pagination import Page

CONFIRM_REGISTER = "property.register.approve"


class StillInUse(Conflict):
    code = "property.unit_in_use"
    title = "Somebody owns, lives in or parks for this flat"


@dataclass
class Household:
    occupancy: Occupancy
    lease: Lease | None = None
    occupants: list[Occupant] = field(default_factory=list)
    vehicles: list[Vehicle] = field(default_factory=list)
    delegations: list[UnitDelegation] = field(default_factory=list)


@dataclass
class UnitRegister:
    unit: KnownUnit
    ownership: list[tuple[OwnershipTenure, list[OwnershipShare]]]
    households: list[Household]
    parking: list[tuple[ParkingAllotment, str]]
    members: Sequence[MemberRecord]
    certificates: list[tuple[ShareCertificate, list[uuid.UUID]]]
    people: dict[uuid.UUID, KnownParty]


def read_unit_register(uow: SocietyUnitOfWork, unit_id: uuid.UUID) -> UnitRegister:
    """With everything that was ever recorded, except what was entered wrongly. Only for people who
    look after the whole register. Residents read `homes`."""
    uow.authorise(READ_REGISTER)
    unit = known_units(uow, [unit_id]).get(unit_id)
    if unit is None:
        raise NotFound

    def history[R: DatedRow](table: type[R]) -> Sequence[R]:
        """Newest first. Without a known start it was there from the beginning."""
        return uow.session.scalars(
            select(table)
            .where(
                table.society_id == uow.society_id,
                table.unit_id == unit_id,  # type: ignore[attr-defined]
                table.superseded_at.is_(None),
            )
            .order_by(func.lower(table.period).desc().nulls_last(), table.id.desc())
        ).all()

    tenures = history(OwnershipTenure)
    shares = shares_of(uow, [tenure.id for tenure in tenures])
    homes = households(uow, history(Occupancy))
    allotments = history(ParkingAllotment)
    slots = _slot_labels(uow, [row.slot_id for row in allotments])
    seen = uow.may(READ_MEMBERS)
    members = history(MemberRecord) if seen else []
    certificates = history(ShareCertificate) if seen else []
    holders: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for holder in uow.session.scalars(
        select(ShareCertificateHolder)
        .where(
            ShareCertificateHolder.society_id == uow.society_id,
            ShareCertificateHolder.certificate_id.in_([row.id for row in certificates]),
        )
        .order_by(ShareCertificateHolder.position)
    ):
        holders[holder.certificate_id].append(holder.party_id)
    people = known_parties(
        uow,
        {share.party_id for group in shares.values() for share in group}
        | {tenure.primary_party_id for tenure in tenures}
        | {occupant.party_id for home in homes for occupant in home.occupants}
        | {row.party_id for row in members}
        | {party for group in holders.values() for party in group},
    )
    return UnitRegister(
        unit,
        [(tenure, shares[tenure.id]) for tenure in tenures],
        homes,
        [(row, slots[row.slot_id]) for row in allotments],
        # Present ones first, joint holders in their order.
        sorted(members, key=lambda row: (row.period.upper is not None, row.holder_order)),
        [(row, holders[row.id]) for row in certificates],
        people,
    )


def shares_of(
    uow: SocietyUnitOfWork, tenure_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, list[OwnershipShare]]:
    found: dict[uuid.UUID, list[OwnershipShare]] = {tenure_id: [] for tenure_id in tenure_ids}
    for share in uow.session.scalars(
        select(OwnershipShare)
        .where(
            OwnershipShare.society_id == uow.society_id, OwnershipShare.tenure_id.in_(tenure_ids)
        )
        .order_by(OwnershipShare.position)
    ):
        found[share.tenure_id].append(share)
    return found


def households(uow: SocietyUnitOfWork, rows: Sequence[Occupancy]) -> list[Household]:
    homes = {row.id: Household(row) for row in rows}
    for lease in uow.session.scalars(
        select(Lease).where(Lease.society_id == uow.society_id, Lease.occupancy_id.in_(homes))
    ):
        homes[lease.occupancy_id].lease = lease
    for occupant in uow.session.scalars(
        select(Occupant)
        .where(
            Occupant.society_id == uow.society_id,
            Occupant.occupancy_id.in_(homes),
            Occupant.superseded_at.is_(None),
        )
        .order_by(Occupant.id)
    ):
        homes[occupant.occupancy_id].occupants.append(occupant)
    for vehicle in uow.session.scalars(
        select(Vehicle)
        .where(
            Vehicle.society_id == uow.society_id,
            Vehicle.occupancy_id.in_(homes),
            Vehicle.superseded_at.is_(None),
        )
        .order_by(Vehicle.id)
    ):
        homes[vehicle.occupancy_id].vehicles.append(vehicle)
    for given in uow.session.scalars(
        select(UnitDelegation)
        .where(
            UnitDelegation.society_id == uow.society_id,
            UnitDelegation.occupancy_id.in_(homes),
            UnitDelegation.superseded_at.is_(None),
        )
        .order_by(UnitDelegation.id)
    ):
        homes[given.occupancy_id].delegations.append(given)
    return list(homes.values())


def _slot_labels(uow: SocietyUnitOfWork, ids: Collection[uuid.UUID]) -> dict[uuid.UUID, str]:
    rows = uow.session.execute(
        select(ParkingSlot.id, ParkingSlot.label).where(
            ParkingSlot.society_id == uow.society_id, ParkingSlot.id.in_(ids)
        )
    )
    return {row.id: row.label for row in rows}


def parking_of(
    uow: SocietyUnitOfWork, clock: Clock, unit_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, list[str]]:
    found: dict[uuid.UUID, list[str]] = defaultdict(list)
    for unit_id, label in uow.session.execute(
        select(ParkingAllotment.unit_id, ParkingSlot.label)
        .join(
            ParkingSlot,
            (ParkingSlot.society_id == ParkingAllotment.society_id)
            & (ParkingSlot.id == ParkingAllotment.slot_id),
        )
        .where(
            holds_on(ParkingAllotment, uow.society_id, india_date(clock.now())),
            ParkingAllotment.unit_id.in_(unit_ids),
        )
        .order_by(ParkingSlot.sort_key)
    ):
        found[unit_id].append(label)
    return found


# The list of flats


@dataclass(frozen=True)
class RegisterLine:
    unit: KnownUnit
    owners: list[str]
    # Empty when nobody lives there.
    lived_in_by: OccupancyKind | None
    residents: list[str]


def list_register(
    uow: SocietyUnitOfWork, clock: Clock, chosen: UnitFilter, *, limit: int, cursor: str | None
) -> Page[RegisterLine]:
    """Who owns and who lives in each flat today."""
    uow.authorise(READ_REGISTER)
    page = find_units(uow, chosen, limit=limit, cursor=cursor)
    ids, today = [unit.id for unit in page.items], india_date(clock.now())
    tenures = uow.session.scalars(
        select(OwnershipTenure).where(
            holds_on(OwnershipTenure, uow.society_id, today), OwnershipTenure.unit_id.in_(ids)
        )
    ).all()
    shares = shares_of(uow, [tenure.id for tenure in tenures])
    homes = uow.session.scalars(
        select(Occupancy)
        .where(holds_on(Occupancy, uow.society_id, today), Occupancy.unit_id.in_(ids))
        .order_by(Occupancy.household)
    ).all()
    people = known_parties(
        uow,
        {share.party_id for group in shares.values() for share in group}
        | {home.primary_party_id for home in homes},
    )
    owners = {
        tenure.unit_id: [people[share.party_id].display_name for share in shares[tenure.id]]
        for tenure in tenures
    }
    living: dict[uuid.UUID, list[Occupancy]] = defaultdict(list)
    for home in homes:
        living[home.unit_id].append(home)
    return Page(
        [
            RegisterLine(
                KnownUnit(unit.id, unit.label, unit.sort_key, unit.node_id, unit.floor_label),
                owners.get(unit.id, []),
                OccupancyKind(living[unit.id][0].kind) if living[unit.id] else None,
                [people[home.primary_party_id].display_name for home in living[unit.id]],
            )
            for unit in page.items
        ],
        page.next_cursor,
    )


@dataclass(frozen=True)
class PartyFlat:
    party_id: uuid.UUID
    unit: KnownUnit
    owns: bool
    lives_there: bool


def flats_of(
    uow: SocietyUnitOfWork, clock: Clock, party_ids: Collection[uuid.UUID]
) -> list[PartyFlat]:
    """What tells two people of the same name apart: the flats they own or live in today."""
    uow.authorise(READ_REGISTER)
    today = india_date(clock.now())
    owned = {
        (row.party_id, row.unit_id)
        for row in uow.session.execute(
            select(OwnershipShare.party_id, OwnershipTenure.unit_id)
            .join(
                OwnershipTenure,
                (OwnershipTenure.society_id == OwnershipShare.society_id)
                & (OwnershipTenure.id == OwnershipShare.tenure_id),
            )
            .where(
                holds_on(OwnershipTenure, uow.society_id, today),
                OwnershipShare.party_id.in_(party_ids),
            )
        )
    }
    homes = {
        (row.party_id, row.unit_id)
        for row in uow.session.execute(
            select(Occupant.party_id, Occupancy.unit_id)
            .join(
                Occupancy,
                (Occupancy.society_id == Occupant.society_id)
                & (Occupancy.id == Occupant.occupancy_id),
            )
            .where(
                holds_on(Occupancy, uow.society_id, today),
                holds_on(Occupant, uow.society_id, today),
                Occupant.party_id.in_(party_ids),
            )
        )
    }
    units = known_units(uow, {unit_id for _, unit_id in owned | homes})
    return sorted(
        (
            PartyFlat(pair[0], units[pair[1]], pair in owned, pair in homes)
            for pair in owned | homes
        ),
        key=lambda flat: (flat.unit.sort_key, flat.party_id),
    )


# Counts, and the society's word that a part is right


@dataclass(frozen=True)
class Confirmation:
    part: RegisterPart
    records_now: int
    # The latest confirmation, if there is one.
    records: int | None = None
    confirmed_at: datetime | None = None
    note: str | None = None


def read_confirmations(uow: SocietyUnitOfWork, clock: Clock) -> list[Confirmation]:
    uow.authorise(READ_REGISTER)
    return _confirmations(uow, clock)


def _confirmations(uow: SocietyUnitOfWork, clock: Clock) -> list[Confirmation]:
    counts = _counts(uow, clock)
    latest = {
        row.part: row
        for row in uow.session.scalars(
            select(RegisterConfirmation)
            .where(RegisterConfirmation.society_id == uow.society_id)
            .order_by(RegisterConfirmation.id)
        )
    }
    return [
        Confirmation(part, counts[part], row.records, row.confirmed_at, row.note)
        if (row := latest.get(part))
        else Confirmation(part, counts[part])
        for part in RegisterPart
    ]


def _counts(uow: SocietyUnitOfWork, clock: Clock) -> dict[RegisterPart, int]:
    tables: dict[RegisterPart, type[DatedRow]] = {
        RegisterPart.OWNERS: OwnershipTenure,
        RegisterPart.RESIDENTS: Occupancy,
        RegisterPart.MEMBERS: MemberRecord,
        RegisterPart.PARKING: ParkingAllotment,
    }
    today = india_date(clock.now())
    return {
        part: uow.session.scalar(
            select(func.count()).select_from(table).where(holds_on(table, uow.society_id, today))
        )
        or 0
        for part, table in tables.items()
    }


def confirm_register(
    uow: SocietyUnitOfWork, clock: Clock, part: RegisterPart, note: str | None
) -> list[Confirmation]:
    """The secretary has compared this part with the society's own books."""
    uow.authorise(CONFIRM_REGISTER)
    row_id = new_id()
    uow.session.add(
        RegisterConfirmation(
            id=row_id,
            society_id=uow.society_id,
            part=part,
            records=_counts(uow, clock)[part],
            note=note,
            confirmed_at=clock.now(),
            confirmed_by=uow.context.actor.user_id,
        )
    )
    uow.session.flush()
    audit(uow, clock, "register.confirmed", row_id, {"part": part}, note)
    return _confirmations(uow, clock)


def remove_unit(uow: SocietyUnitOfWork, clock: Clock, unit_id: uuid.UUID, reason: str) -> None:
    """For a flat that was added by mistake or no longer exists."""
    uow.authorise(MANAGE_STRUCTURE)
    unit = current_unit(uow, unit_id, lock=True)
    today = india_date(clock.now())
    tables = (OwnershipTenure, Occupancy, MemberRecord, ShareCertificate, ParkingAllotment)
    for table in tables:
        if uow.session.scalar(
            select(table.id)
            .where(
                not_over(table, uow.society_id, today),
                table.unit_id == unit_id,
            )
            .limit(1)
        ):
            raise StillInUse
    end_unit(uow, clock, unit, today, reason)
