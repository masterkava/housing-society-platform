"""Turns what the use cases return into responses."""

import uuid
from collections.abc import Collection, Mapping

from app.modules.people.public import KnownParty
from app.modules.property.api.schemas import (
    CertificateView,
    DelegationView,
    HomeOwnershipView,
    HomeView,
    LeaseView,
    LetView,
    ListedMember,
    MemberView,
    OccupancyView,
    OccupantView,
    OwnershipView,
    OwnerView,
    PersonView,
    UnitParkingView,
    UnitRegisterView,
    VehicleView,
)
from app.modules.property.application.homes import Home, Homes
from app.modules.property.application.register import Household, UnitRegister
from app.modules.property.infrastructure.tables import (
    Lease,
    MemberRecord,
    OwnershipShare,
    ShareCertificate,
)
from app.modules.society.public import KnownUnit

People = Mapping[uuid.UUID, KnownParty]
Units = Mapping[uuid.UUID, KnownUnit]


def person(people: People, party_id: uuid.UUID) -> PersonView:
    """With the id in use now, also when the register knows an older one."""
    found = people[party_id]
    return PersonView(id=found.id, display_name=found.display_name)


def _owners(people: People, shares: Collection[OwnershipShare]) -> list[OwnerView]:
    return [
        OwnerView(
            **person(people, share.party_id).model_dump(),
            numerator=share.numerator,
            denominator=share.denominator,
        )
        for share in shares
    ]


def _lease(lease: Lease | None) -> LeaseView | None:
    if lease is None:
        return None
    return LeaseView(
        version=lease.version,
        starts=lease.term.lower,
        ends=lease.term.upper,
        document=lease.document,
        police_check=lease.police_check,
    )


def _delegations(home: Household) -> list[DelegationView]:
    return [
        DelegationView(id=row.id, party_id=row.party_id, power=row.power, until=row.period.upper)
        for row in home.delegations
    ]


def occupancy(home: Household, people: People, mine: Collection[uuid.UUID] = ()) -> OccupancyView:
    row = home.occupancy
    return OccupancyView(
        id=row.id,
        kind=row.kind,
        household=row.household,
        primary=person(people, row.primary_party_id),
        children_count=row.children_count,
        since=row.period.lower,
        until=row.period.upper,
        end_reason=row.end_reason,
        lease=_lease(home.lease),
        occupants=[
            OccupantView(
                # The id under which this household knows the person, which delegations use too.
                id=one.party_id,
                display_name=people[one.party_id].display_name,
                occupant_id=one.id,
                relationship=one.relationship,
                since=one.period.lower,
                until=one.period.upper,
                is_me=one.party_id in mine,
            )
            for one in home.occupants
        ],
        vehicles=[
            VehicleView(
                id=one.id,
                kind=one.kind,
                registration_number=one.registration_number,
                until=one.period.upper,
            )
            for one in home.vehicles
        ],
        delegations=_delegations(home),
    )


def member(row: MemberRecord, people: People) -> MemberView:
    return MemberView(
        id=row.id,
        party=person(people, row.party_id),
        member_class=row.class_,
        register_number=row.register_number,
        holder_order=row.holder_order,
        since=row.period.lower,
        until=row.period.upper,
        end_reason=row.end_reason,
    )


def listed_member(row: MemberRecord, people: People, units: Units) -> ListedMember:
    return ListedMember(
        **dict(member(row, people)), unit_id=row.unit_id, unit_label=units[row.unit_id].label
    )


def certificate(
    row: ShareCertificate, holders: Collection[uuid.UUID], people: People
) -> CertificateView:
    return CertificateView(
        id=row.id,
        number=row.number,
        shares=row.shares,
        first_share=row.first_share,
        last_share=row.last_share,
        holders=[person(people, holder) for holder in holders],
        since=row.period.lower,
        until=row.period.upper,
        ended_as=row.ended_as,
    )


def unit_register(found: UnitRegister) -> UnitRegisterView:
    people = found.people
    return UnitRegisterView(
        unit_id=found.unit.id,
        unit_label=found.unit.label,
        ownership=[
            OwnershipView(
                id=row.id,
                since=row.period.lower,
                until=row.period.upper,
                basis=row.basis,
                document=row.document,
                primary_party_id=people[row.primary_party_id].id,
                owners=_owners(people, shares),
            )
            for row, shares in found.ownership
        ],
        occupancies=[occupancy(home, people) for home in found.households],
        members=[member(row, people) for row in found.members],
        certificates=[certificate(row, holders, people) for row, holders in found.certificates],
        parking=[
            UnitParkingView(
                slot_id=row.slot_id, label=label, since=row.period.lower, until=row.period.upper
            )
            for row, label in found.parking
        ],
    )


def _home(home: Home, homes: Homes) -> HomeView:
    people, let = homes.people, home.let_to
    return HomeView(
        unit_id=home.unit.id,
        unit_label=home.unit.label,
        building=home.building,
        floor_label=home.unit.floor_label,
        acting_for=person(people, home.acting_for) if home.acting_for else None,
        ownership=HomeOwnershipView(
            since=home.owned.tenure.period.lower, owners=_owners(people, home.owned.shares)
        )
        if home.owned
        else None,
        household=occupancy(home.household, people, homes.mine) if home.household else None,
        let_to=LetView(
            occupancy_id=let.occupancy.id,
            kind=let.occupancy.kind,
            resident=PersonView(
                id=let.occupancy.primary_party_id,
                display_name=people[let.occupancy.primary_party_id].display_name,
            ),
            since=let.occupancy.period.lower,
            lease=_lease(let.lease),
            delegations=_delegations(let),
        )
        if let
        else None,
        parking=home.parking,
        may_as_owner=sorted(home.may_as_owner),
        may_at_home=sorted(home.may_at_home),
    )


def home_list(homes: Homes) -> list[HomeView]:
    return [_home(home, homes) for home in homes.items]
