"""The register of flats: owners, residents, members, parking. And each person's own homes."""

import uuid
from collections.abc import Sequence
from fractions import Fraction
from typing import Annotated

from fastapi import Depends, Query

from app.core.database import SocietyUnitOfWork
from app.core.errors import FieldError, Invalid
from app.core.fields import Cursor, Day, Limit, Search
from app.core.http import (
    ClockDep,
    IdempotentCommand,
    in_society,
    problem_responses,
    society_router,
)
from app.modules.access.public import VaultDep
from app.modules.identity.public import (
    Contact,
    ContactKind,
    ContactVault,
    NotAContact,
    ProtectedContact,
)
from app.modules.people.public import known_parties
from app.modules.property.api import views
from app.modules.property.api.dependencies import PropertyDep
from app.modules.property.api.schemas import (
    AllotInput,
    CertificateEndInput,
    CertificateInput,
    ChildrenInput,
    ConfirmationInput,
    ConfirmationList,
    ConfirmationView,
    DelegationInput,
    EndInput,
    HomeList,
    ImportInput,
    ImportRow,
    ImportView,
    LeaseChange,
    LeaseInput,
    MemberInput,
    MemberList,
    MemberPage,
    MemberRegister,
    OccupancyInput,
    OwnershipCorrection,
    OwnershipInput,
    PartyFlatList,
    PartyFlatView,
    PersonAtHomeInput,
    ReasonInput,
    RegisteredMember,
    RegisterLineView,
    RegisterPage,
    SlotBatch,
    SlotList,
    SlotView,
    UnitRegisterView,
    VehicleInput,
)
from app.modules.property.application.common import READ_REGISTER, UPDATE_REGISTER
from app.modules.property.application.grants import DELEGATE, HOUSEHOLD, VEHICLES
from app.modules.property.application.homes import READ_HOMES, list_homes
from app.modules.property.application.member_register import member_list, member_register
from app.modules.property.application.members import (
    MANAGE_MEMBERS,
    READ_MEMBERS,
    NewCertificate,
    NewMember,
    admit_member,
    end_certificate,
    end_member,
    issue_certificate,
    list_members,
)
from app.modules.property.application.occupancy import (
    MANAGE_OCCUPANCY,
    NewLease,
    NewOccupancy,
    NewOccupant,
    NewPersonAtHome,
    add_occupant,
    add_vehicle,
    count_children,
    end_occupancy,
    give_power,
    remove_occupant,
    remove_vehicle,
    save_lease,
    start_occupancy,
    take_power,
)
from app.modules.property.application.ownership import (
    NewOwnership,
    correct_ownership,
    transfer_ownership,
)
from app.modules.property.application.parking import (
    MANAGE_PARKING,
    NewSlot,
    add_slots,
    allot_slot,
    list_slots,
    release_slot,
    remove_slot,
)
from app.modules.property.application.register import (
    CONFIRM_REGISTER,
    Confirmation,
    confirm_register,
    flats_of,
    list_register,
    read_confirmations,
    read_unit_register,
    remove_unit,
)
from app.modules.property.application.register_import import (
    IMPORT_REGISTER,
    Row,
    import_register,
)
from app.modules.property.domain.register import Share
from app.modules.property.infrastructure.tables import ParkingAllotment, ParkingSlot
from app.modules.society.public import MANAGE_STRUCTURE, UnitFilter, known_units
from app.shared.pagination import DEFAULT_PAGE_SIZE

router = society_router("property")
CONFLICT = problem_responses(409)


# One flat, and all flats


@router.get("/register", operation_id="listRegister", summary="Who owns and who lives in each flat")
def get_register(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_REGISTER)],
    clock: ClockDep,
    node_id: uuid.UUID | None = None,
    q: Search = None,
    limit: Limit = DEFAULT_PAGE_SIZE,
    cursor: Cursor = None,
) -> RegisterPage:
    page = list_register(uow, clock, UnitFilter(node_id, q), limit=limit, cursor=cursor)
    return RegisterPage(
        items=[
            RegisterLineView(
                unit_id=line.unit.id,
                label=line.unit.label,
                node_id=line.unit.node_id,
                floor_label=line.unit.floor_label,
                owners=line.owners,
                lived_in_by=line.lived_in_by,
                residents=line.residents,
            )
            for line in page.items
        ],
        next_cursor=page.next_cursor,
    )


@router.get(
    "/party-flats",
    operation_id="listPartyFlats",
    summary="The flats that some people own or live in today",
)
def get_party_flats(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_REGISTER)],
    clock: ClockDep,
    party_id: Annotated[list[uuid.UUID], Query(min_length=1, max_length=100)],
) -> PartyFlatList:
    return PartyFlatList(
        items=[
            PartyFlatView(
                party_id=flat.party_id,
                unit_id=flat.unit.id,
                label=flat.unit.label,
                owns=flat.owns,
                lives_there=flat.lives_there,
            )
            for flat in flats_of(uow, clock, party_id)
        ]
    )


@router.get(
    "/units/{unit_id}/register",
    operation_id="getUnitRegister",
    summary="Owners, residents, members and parking of one flat, with the past",
)
def get_unit_register(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_REGISTER)], unit_id: uuid.UUID
) -> UnitRegisterView:
    return views.unit_register(read_unit_register(uow, unit_id))


def _confirmations(rows: Sequence[Confirmation]) -> ConfirmationList:
    return ConfirmationList(items=[ConfirmationView.model_validate(vars(row)) for row in rows])


@router.get(
    "/register-confirmations",
    operation_id="listRegisterConfirmations",
    summary="How much is recorded, and which parts the society has confirmed",
)
def get_confirmations(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_REGISTER)], clock: ClockDep
) -> ConfirmationList:
    return _confirmations(read_confirmations(uow, clock))


@router.post(
    "/register-confirmations",
    status_code=201,
    operation_id="confirmRegister",
    summary="Confirm that a part agrees with the society's own books",
)
def post_confirmation(
    uow: Annotated[SocietyUnitOfWork, in_society(CONFIRM_REGISTER)],
    clock: ClockDep,
    body: ConfirmationInput,
) -> ConfirmationList:
    return _confirmations(confirm_register(uow, clock, body.part, body.note))


# Ownership


def _ownership(body: OwnershipInput) -> NewOwnership:
    return NewOwnership(
        [Share(one.party_id, one.numerator, one.denominator) for one in body.owners],
        body.primary_party_id,
        body.since,
        body.basis,
        body.document,
    )


@router.post(
    "/units/{unit_id}/ownership",
    status_code=201,
    operation_id="transferOwnership",
    summary="Record the owners, or a sale to new ones",
    responses=CONFLICT,
)
def post_transfer_ownership(
    uow: Annotated[SocietyUnitOfWork, in_society(UPDATE_REGISTER)],
    clock: ClockDep,
    unit_id: uuid.UUID,
    body: OwnershipInput,
) -> UnitRegisterView:
    row = transfer_ownership(uow, clock, unit_id, _ownership(body))
    return views.unit_register(read_unit_register(uow, row.unit_id))


@router.post(
    "/ownership-tenures/{tenure_id}/correct",
    operation_id="correctOwnership",
    summary="Replace a wrong entry. It is kept and marked",
    responses=CONFLICT,
)
def post_correct_ownership(
    uow: Annotated[SocietyUnitOfWork, in_society(UPDATE_REGISTER)],
    clock: ClockDep,
    tenure_id: uuid.UUID,
    body: OwnershipCorrection,
) -> UnitRegisterView:
    row = correct_ownership(uow, clock, tenure_id, _ownership(body), body.reason)
    return views.unit_register(read_unit_register(uow, row.unit_id))


# Living there


def _lease(body: LeaseInput) -> NewLease:
    return NewLease(body.starts, body.ends, body.document, body.police_check)


@router.post(
    "/units/{unit_id}/occupancies",
    status_code=201,
    operation_id="startOccupancy",
    summary="Record who moves in",
    responses=CONFLICT,
)
def post_start_occupancy(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE_OCCUPANCY)],
    clock: ClockDep,
    unit_id: uuid.UUID,
    body: OccupancyInput,
) -> UnitRegisterView:
    new = NewOccupancy(
        body.kind,
        body.primary_party_id,
        body.since,
        body.until,
        body.household,
        body.children_count,
        [NewOccupant(one.party_id, one.relationship) for one in body.others],
        _lease(body.lease) if body.lease else None,
    )
    row = start_occupancy(uow, clock, unit_id, new)
    return views.unit_register(read_unit_register(uow, row.unit_id))


@router.post(
    "/occupancies/{occupancy_id}/end",
    operation_id="endOccupancy",
    summary="Record the move-out. Access ends on that day",
    responses=CONFLICT,
)
def post_end_occupancy(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE_OCCUPANCY)],
    clock: ClockDep,
    occupancy_id: uuid.UUID,
    body: EndInput,
) -> UnitRegisterView:
    row = end_occupancy(uow, clock, occupancy_id, body.on, body.reason)
    return views.unit_register(read_unit_register(uow, row.unit_id))


@router.put(
    "/occupancies/{occupancy_id}/lease",
    operation_id="saveLease",
    summary="Save the agreement and the state of the police check",
    responses=CONFLICT,
)
def put_save_lease(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE_OCCUPANCY)],
    clock: ClockDep,
    occupancy_id: uuid.UUID,
    body: LeaseChange,
) -> UnitRegisterView:
    row = save_lease(uow, clock, occupancy_id, body.version, _lease(body))
    return views.unit_register(read_unit_register(uow, row.unit_id))


# The household itself, or the office for it


def _protected(
    vault: ContactVault, kind: ContactKind, value: str | None, field: str
) -> list[ProtectedContact]:
    if not value:
        return []
    try:
        return [vault.protect(Contact.parse(kind, value))]
    except NotAContact as error:
        raise Invalid(fields=[FieldError(field, f"{kind}_invalid", str(error))]) from error


@router.post(
    "/occupancies/{occupancy_id}/occupants",
    status_code=204,
    operation_id="addOccupant",
    summary="Add an adult to the household",
    responses=CONFLICT,
)
def post_add_occupant(
    uow: Annotated[SocietyUnitOfWork, in_society(HOUSEHOLD)],
    vault: VaultDep,
    clock: ClockDep,
    occupancy_id: uuid.UUID,
    body: PersonAtHomeInput,
) -> None:
    if (body.party_id is None) == (body.display_name is None):
        raise Invalid(fields=[FieldError("body.display_name", "missing", "Enter a name")])
    who = body.party_id or NewPersonAtHome(
        body.display_name or "", _protected(vault, ContactKind.PHONE, body.phone, "body.phone")
    )
    add_occupant(uow, clock, occupancy_id, who, body.relationship)


@router.post(
    "/occupants/{occupant_id}/end",
    status_code=204,
    operation_id="removeOccupant",
    summary="Take somebody off the household",
    responses=CONFLICT,
)
def post_remove_occupant(
    uow: Annotated[SocietyUnitOfWork, in_society(HOUSEHOLD)],
    clock: ClockDep,
    occupant_id: uuid.UUID,
) -> None:
    remove_occupant(uow, clock, occupant_id)


@router.put(
    "/occupancies/{occupancy_id}/children",
    status_code=204,
    operation_id="countChildren",
    summary="Say how many children live there. They are never named",
    responses=CONFLICT,
)
def put_count_children(
    uow: Annotated[SocietyUnitOfWork, in_society(HOUSEHOLD)],
    clock: ClockDep,
    occupancy_id: uuid.UUID,
    body: ChildrenInput,
) -> None:
    count_children(uow, clock, occupancy_id, body.children_count)


@router.post(
    "/occupancies/{occupancy_id}/vehicles",
    status_code=204,
    operation_id="addVehicle",
    summary="Register a vehicle",
    responses=CONFLICT,
)
def post_add_vehicle(
    uow: Annotated[SocietyUnitOfWork, in_society(VEHICLES)],
    clock: ClockDep,
    occupancy_id: uuid.UUID,
    body: VehicleInput,
) -> None:
    add_vehicle(uow, clock, occupancy_id, body.kind, body.registration_number)


@router.post(
    "/vehicles/{vehicle_id}/end",
    status_code=204,
    operation_id="removeVehicle",
    summary="Remove a vehicle",
    responses=CONFLICT,
)
def post_remove_vehicle(
    uow: Annotated[SocietyUnitOfWork, in_society(VEHICLES)],
    clock: ClockDep,
    vehicle_id: uuid.UUID,
) -> None:
    remove_vehicle(uow, clock, vehicle_id)


@router.post(
    "/occupancies/{occupancy_id}/delegations",
    status_code=204,
    operation_id="giveUnitPower",
    summary="Allow a tenant or somebody in your household to do something",
    responses=CONFLICT,
)
def post_give_unit_power(
    uow: Annotated[SocietyUnitOfWork, in_society(DELEGATE)],
    clock: ClockDep,
    occupancy_id: uuid.UUID,
    body: DelegationInput,
) -> None:
    give_power(uow, clock, occupancy_id, body.party_id, body.power)


@router.post(
    "/delegations/{delegation_id}/end",
    status_code=204,
    operation_id="takeUnitPower",
    summary="Take that permission back",
    responses=CONFLICT,
)
def post_take_unit_power(
    uow: Annotated[SocietyUnitOfWork, in_society(DELEGATE)],
    clock: ClockDep,
    delegation_id: uuid.UUID,
) -> None:
    take_power(uow, clock, delegation_id)


@router.get("/homes", operation_id="listHomes", summary="Your own flats, as owner or resident")
def get_homes(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_HOMES)], clock: ClockDep
) -> HomeList:
    return HomeList(items=views.home_list(list_homes(uow, clock)))


# Members and share certificates


@router.get(
    "/member-records", operation_id="listMembers", summary="The member register, by its numbers"
)
def get_members(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_MEMBERS)],
    clock: ClockDep,
    limit: Limit = DEFAULT_PAGE_SIZE,
    cursor: Cursor = None,
) -> MemberPage:
    page = list_members(uow, clock, limit=limit, cursor=cursor)
    people = known_parties(uow, {row.party_id for row in page.items})
    units = known_units(uow, {row.unit_id for row in page.items})
    return MemberPage(
        items=[views.listed_member(row, people, units) for row in page.items],
        next_cursor=page.next_cursor,
    )


@router.get(
    "/member-register",
    operation_id="getMemberRegister",
    summary="The whole register of members with their share certificates, also those who left",
)
def get_member_register(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_MEMBERS)],
) -> MemberRegister:
    found = member_register(uow)
    return MemberRegister(
        items=[
            RegisteredMember(
                **dict(views.listed_member(row, found.people, found.units)),
                certificates=[
                    views.certificate(one, holders, found.people)
                    for one, holders in found.held_by(row)
                ],
            )
            for row in found.members
        ]
    )


@router.get(
    "/member-list", operation_id="getMemberList", summary="The list of the members of one day"
)
def get_member_list(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_MEMBERS)], as_of: Day
) -> MemberList:
    found = member_list(uow, as_of)
    return MemberList(
        as_of=as_of,
        items=[views.listed_member(row, found.people, found.units) for row in found.members],
    )


@router.post(
    "/units/{unit_id}/members",
    status_code=201,
    operation_id="admitMember",
    summary="Enter somebody in the member register",
    responses=CONFLICT,
)
def post_admit_member(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE_MEMBERS)],
    clock: ClockDep,
    unit_id: uuid.UUID,
    body: MemberInput,
) -> UnitRegisterView:
    row = admit_member(uow, clock, unit_id, NewMember(**body.model_dump()))
    return views.unit_register(read_unit_register(uow, row.unit_id))


@router.post(
    "/member-records/{record_id}/end",
    operation_id="endMember",
    summary="Record that the membership ended",
    responses=CONFLICT,
)
def post_end_member(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE_MEMBERS)],
    clock: ClockDep,
    record_id: uuid.UUID,
    body: EndInput,
) -> UnitRegisterView:
    row = end_member(uow, clock, record_id, body.on, body.reason)
    return views.unit_register(read_unit_register(uow, row.unit_id))


@router.post(
    "/units/{unit_id}/share-certificates",
    status_code=201,
    operation_id="issueCertificate",
    summary="Record a share certificate",
    responses=CONFLICT,
)
def post_issue_certificate(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE_MEMBERS)],
    clock: ClockDep,
    unit_id: uuid.UUID,
    body: CertificateInput,
) -> UnitRegisterView:
    row = issue_certificate(uow, clock, unit_id, NewCertificate(**body.model_dump()))
    return views.unit_register(read_unit_register(uow, row.unit_id))


@router.post(
    "/share-certificates/{certificate_id}/end",
    operation_id="endCertificate",
    summary="Record that it was transferred or replaced",
    responses=CONFLICT,
)
def post_end_certificate(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE_MEMBERS)],
    clock: ClockDep,
    certificate_id: uuid.UUID,
    body: CertificateEndInput,
) -> UnitRegisterView:
    row = end_certificate(uow, clock, certificate_id, body.on, body.ended_as, body.reason)
    return views.unit_register(read_unit_register(uow, row.unit_id))


# Parking


def _slots(
    uow: SocietyUnitOfWork, rows: Sequence[tuple[ParkingSlot, ParkingAllotment | None]]
) -> list[SlotView]:
    units = known_units(uow, {row.unit_id for _, row in rows if row})
    return [
        SlotView(
            id=slot.id,
            label=slot.label,
            kind=slot.kind,
            node_id=slot.node_id,
            unit_id=row.unit_id if row else None,
            unit_label=units[row.unit_id].label if row else None,
            since=row.period.lower if row else None,
            until=row.period.upper if row else None,
        )
        for slot, row in rows
    ]


@router.get("/parking-slots", operation_id="listParkingSlots", summary="All parking places")
def get_slots(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_REGISTER)], clock: ClockDep
) -> SlotList:
    return SlotList(items=_slots(uow, list_slots(uow, clock)))


@router.post(
    "/parking-slots",
    status_code=201,
    operation_id="createParkingSlots",
    summary="Add parking places",
    responses=CONFLICT,
)
def post_slots(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE_PARKING)], clock: ClockDep, body: SlotBatch
) -> SlotList:
    new = [NewSlot(one.label, one.kind, one.node_id) for one in body.items]
    return SlotList(items=_slots(uow, [(slot, None) for slot in add_slots(uow, clock, new)]))


@router.post(
    "/parking-slots/{slot_id}/allot",
    status_code=204,
    operation_id="allotParkingSlot",
    summary="Give the place to a flat",
    responses=CONFLICT,
)
def post_allot_parking_slot(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE_PARKING)],
    clock: ClockDep,
    slot_id: uuid.UUID,
    body: AllotInput,
) -> None:
    allot_slot(uow, clock, slot_id, body.unit_id, body.since)


@router.post(
    "/parking-slots/{slot_id}/release",
    status_code=204,
    operation_id="releaseParkingSlot",
    summary="End the allotment",
    responses=CONFLICT,
)
def post_release_parking_slot(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE_PARKING)],
    clock: ClockDep,
    slot_id: uuid.UUID,
    body: EndInput,
) -> None:
    release_slot(uow, clock, slot_id, body.on, body.reason)


@router.post(
    "/parking-slots/{slot_id}/remove",
    status_code=204,
    operation_id="removeParkingSlot",
    summary="Remove a free place",
    responses=CONFLICT,
)
def post_remove_parking_slot(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE_PARKING)],
    clock: ClockDep,
    slot_id: uuid.UUID,
) -> None:
    remove_slot(uow, clock, slot_id)


# Bringing the lists in, and taking out what does not exist


def _row(number: int, row: ImportRow, vault: ContactVault, wrong: list[FieldError]) -> Row:
    contacts: list[ProtectedContact] = []
    for kind, value in ((ContactKind.PHONE, row.phone), (ContactKind.EMAIL, row.email)):
        try:
            contacts += _protected(vault, kind, value, f"body.rows.{number}.{kind}")
        except Invalid as error:
            wrong += error.fields
    share = Fraction(row.share) if row.share else None
    values = row.model_dump(exclude={"phone", "email", "share"})
    return Row(number=number, contacts=contacts, share=share, **values)


@router.post(
    "/register-imports",
    operation_id="importRegister",
    summary="Fill the register from the society's lists. All rows are saved, or none",
    responses=CONFLICT,
)
def post_import(
    uow: Annotated[SocietyUnitOfWork, in_society(IMPORT_REGISTER)],
    vault: VaultDep,
    clock: ClockDep,
    command: Annotated[IdempotentCommand, Depends()],
    above: PropertyDep,
    body: ImportInput,
) -> ImportView:
    def run() -> ImportView:
        wrong: list[FieldError] = []
        rows = [_row(number, row, vault, wrong) for number, row in enumerate(body.rows)]
        if wrong:
            raise Invalid(fields=wrong)
        result = import_register(
            uow,
            clock,
            rows,
            area_kind=body.area_kind,
            keep_old_dues=above.keep_old_dues,
            dry_run=body.dry_run,
        )
        return ImportView.model_validate({"saved": not body.dry_run, **vars(result)})

    return command.run(uow, IMPORT_REGISTER, body, ImportView, run)


@router.post(
    "/units/{unit_id}/remove",
    status_code=204,
    operation_id="removeUnit",
    summary="Take out a flat that nobody owns, lives in or parks for",
    responses=CONFLICT,
)
def post_remove_unit(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE_STRUCTURE)],
    clock: ClockDep,
    unit_id: uuid.UUID,
    body: ReasonInput,
) -> None:
    remove_unit(uow, clock, unit_id, body.reason)
