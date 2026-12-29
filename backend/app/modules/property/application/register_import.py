"""Brings a society's lists in at once: flats, owners, members, residents.

One row is one person in one flat. Either everything is right and all of it is saved, or nothing
is, and every problem names its row.
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from fractions import Fraction

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import DomainError, FieldError, Invalid
from app.modules.identity.public import ProtectedContact
from app.modules.people.public import NewParty, find_by_contacts, insert_parties
from app.modules.platform.public import MemberClass
from app.modules.property.application.common import audit, refuse_own
from app.modules.property.application.members import (
    NewCertificate,
    NewMember,
    insert_certificate,
    insert_member,
)
from app.modules.property.application.occupancy import (
    NewOccupancy,
    NewOccupant,
    insert_occupancy,
)
from app.modules.property.application.ownership import NewOwnership, insert_ownership
from app.modules.property.domain.register import (
    LegalBasis,
    OccupancyKind,
    Relationship,
    Share,
)
from app.modules.property.infrastructure.tables import (
    MemberRecord,
    Occupancy,
    OwnershipTenure,
    ShareCertificate,
)
from app.modules.society.public import (
    KnownUnit,
    NewNode,
    NewUnit,
    NodeKind,
    UnitKind,
    current_jurisdiction,
    insert_node,
    insert_units,
    present_nodes,
    units_by_key,
)
from app.shared.labels import sort_key

IMPORT_REGISTER = "property.register.import"

MAX_ROWS = 2000


@dataclass(frozen=True)
class Row:
    number: int
    flat: str
    name: str
    part: str  # owner, tenant or family
    building: str | None = None
    floor: str | None = None
    kind: UnitKind = UnitKind.FLAT
    contacts: Sequence[ProtectedContact] = field(default=(), repr=False)
    since: date | None = None
    share: Fraction | None = None
    lives_here: bool = False
    relationship: Relationship = Relationship.OTHER
    member_class: MemberClass | None = None
    register_number: str | None = None
    holder_order: int | None = None
    certificate_number: str | None = None
    certificate_shares: int | None = None


@dataclass
class Imported:
    flats: int = 0
    people: int = 0
    owners: int = 0
    members: int = 0
    certificates: int = 0
    let_flats: int = 0
    owner_occupied_flats: int = 0
    empty_flats: int = 0
    new_buildings: list[str] = field(default_factory=list)


class _Problems:
    def __init__(self) -> None:
        self._found: list[FieldError] = []

    def add(self, row: Row, name: str, code: str, message: str) -> None:
        self._found.append(FieldError(f"body.rows.{row.number}.{name}", code, message))

    def raise_any(self) -> None:
        if self._found:
            raise Invalid(fields=self._found)


def import_register(
    uow: SocietyUnitOfWork, clock: Clock, rows: Sequence[Row], *, dry_run: bool
) -> Imported:
    """A dry run does everything and takes it back, so it finds exactly what the real run finds."""
    uow.authorise(IMPORT_REGISTER)
    uow.lock("register_import")
    with uow.session.begin_nested() as attempt:
        result = _import(uow, clock, rows)
        if dry_run:
            attempt.rollback()
            return result
    audit(
        uow,
        clock,
        "register.imported",
        uow.society_id,
        {"flats": str(result.flats), "owners": str(result.owners), "people": str(result.people)},
    )
    return result


def _import(uow: SocietyUnitOfWork, clock: Clock, rows: Sequence[Row]) -> Imported:
    problems, result = _Problems(), Imported()
    flats: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        flats[sort_key(row.flat)].append(row)
    for group in flats.values():
        _check_flat(uow, group, problems)
    problems.raise_any()
    units = _units(uow, clock, flats, problems, result)
    _refuse_filled_flats(uow, flats, units, problems)
    people = _people(uow, clock, rows, result)
    refuse_own(uow, set(people.values()))
    for key, group in flats.items():
        ids = {row.number: people[row.number] for row in group}
        if len(set(ids.values())) < len(ids):
            seen: set[uuid.UUID] = set()
            for row in group:
                if ids[row.number] in seen:
                    problems.add(row, "name", "person_twice", "This person is in this flat already")
                seen.add(ids[row.number])
            continue
        try:
            with uow.session.begin_nested():
                _fill_flat(uow, clock, units[key].id, group, ids, result)
        except DomainError as error:
            problems.add(
                group[0],
                "flat",
                error.code,
                error.fields[0].message if error.fields else error.title,
            )
    problems.raise_any()
    return result


def _check_flat(uow: SocietyUnitOfWork, group: list[Row], problems: _Problems) -> None:
    """What can be seen from the rows alone."""
    first = group[0]
    for row in group[1:]:
        if sort_key(row.building or "") != sort_key(first.building or ""):
            problems.add(row, "building", "building_differs", "Rows of one flat name two buildings")
    owners = [row for row in group if row.part == "owner"]
    if not owners:
        problems.add(first, "part", "owner_missing", "This flat has no owner")
        return
    stated = [row.share for row in owners if row.share is not None]
    if stated and len(stated) < len(owners):
        for row in owners:
            if row.share is None:
                problems.add(row, "share", "share_missing", "The other owners have a share")
    elif stated and sum(stated) != 1:
        for row in owners:
            problems.add(row, "share", "shares_total", "The shares do not make one whole")
    for row in owners[1:]:
        if row.since != owners[0].since:
            problems.add(row, "since", "since_differs", "Owners of one flat need the same date")
    tenants = [row for row in group if row.part == "tenant"]
    if tenants:
        for row in owners:
            if row.lives_here:
                problems.add(row, "lives_here", "both_live_here", "The flat also has a tenant")
        for row in tenants[1:]:
            if row.since != tenants[0].since:
                problems.add(row, "since", "since_differs", "Tenants together need the same date")
    elif not any(row.lives_here for row in owners):
        for row in group:
            if row.part == "family":
                problems.add(row, "part", "nobody_lives_here", "No owner or tenant lives here")
    law, orders = current_jurisdiction(uow), set()
    for position, row in enumerate(_members(owners), 1):
        if _class(row, position) not in law.member_classes:
            problems.add(row, "member_class", "class_unknown", "Not used in this society")
        if not row.register_number:
            problems.add(row, "register_number", "number_missing", "Members need their number")
        order = row.holder_order or position
        if order in orders:
            problems.add(row, "holder_order", "holder_order_taken", "Two members have this place")
        orders.add(order)
    numbered = [row for row in owners if row.certificate_number]
    for row in numbered:
        if not law.issues_share_certificates:
            problems.add(row, "certificate_number", "no_certificates", "Not used in this society")
        elif not _members(owners):
            problems.add(row, "certificate_number", "members_missing", "Name the members first")
        elif not row.certificate_shares:
            problems.add(row, "certificate_shares", "shares_missing", "How many shares?")
        elif row.certificate_number != numbered[0].certificate_number:
            problems.add(row, "certificate_number", "certificate_differs", "One for each flat")


def _members(owners: list[Row]) -> list[Row]:
    return [row for row in owners if row.register_number or row.member_class]


def _class(row: Row, position: int) -> MemberClass:
    return row.member_class or (MemberClass.MEMBER if position == 1 else MemberClass.JOINT)


def _units(
    uow: SocietyUnitOfWork,
    clock: Clock,
    flats: dict[str, list[Row]],
    problems: _Problems,
    result: Imported,
) -> dict[str, KnownUnit]:
    """The flats, with those that are new."""
    nodes: dict[str, list[uuid.UUID]] = defaultdict(list)
    for node in present_nodes(uow):
        nodes[node.sort_key].append(node.id)
    known = units_by_key(uow, flats.keys())
    new: list[NewUnit] = []
    for key, group in flats.items():
        row, node_id = group[0], None
        if row.building:
            named = nodes[sort_key(row.building)]
            if len(named) > 1:
                problems.add(row, "building", "building_unclear", "Several have this name")
                continue
            if not named:
                named.append(insert_node(uow, clock, NewNode(NodeKind.BUILDING, row.building)).id)
                result.new_buildings.append(row.building)
            node_id = named[0]
        if key not in known:
            floor = next((row.floor for row in group if row.floor), None)
            new.append(NewUnit(row.flat, row.kind, node_id, floor))
        elif node_id and known[key].node_id != node_id:
            problems.add(row, "building", "other_building", "This flat is in another building")
    problems.raise_any()
    insert_units(uow, clock, new)
    result.flats = len(new)
    return units_by_key(uow, flats.keys())


def _refuse_filled_flats(
    uow: SocietyUnitOfWork,
    flats: dict[str, list[Row]],
    units: dict[str, KnownUnit],
    problems: _Problems,
) -> None:
    """The import is for the first entry. Later changes are transfers and move-ins."""
    ids = [unit.id for unit in units.values()]
    filled: set[uuid.UUID] = set()
    for table in (OwnershipTenure, Occupancy, MemberRecord, ShareCertificate):
        filled |= set(
            uow.session.scalars(
                select(table.unit_id).where(
                    table.society_id == uow.society_id,
                    table.unit_id.in_(ids),
                    table.superseded_at.is_(None),
                )
            )
        )
    for key, group in flats.items():
        if units[key].id in filled:
            problems.add(group[0], "flat", "flat_has_records", "This flat is filled in already")
    problems.raise_any()


def _people(
    uow: SocietyUnitOfWork, clock: Clock, rows: Sequence[Row], result: Imported
) -> dict[int, uuid.UUID]:
    """The same name with the same number or address is the same person, here and in the register.
    Without either, only within one flat."""
    known = find_by_contacts(uow, {one.hash for row in rows for one in row.contacts})
    group_of: dict[object, int] = {}
    groups: list[list[Row]] = []
    ids: dict[int, uuid.UUID] = {}
    for row in rows:
        name = sort_key(row.name)
        marks: list[object] = [(one.hash, name) for one in row.contacts]
        found = next((known[mark] for mark in marks if mark in known), None)
        if found:
            ids[row.number] = found
            continue
        if not marks:
            marks = [("flat", sort_key(row.flat), name)]
        position = next((group_of[mark] for mark in marks if mark in group_of), None)
        if position is None:
            position = len(groups)
            groups.append([])
        groups[position].append(row)
        group_of.update(dict.fromkeys(marks, position))
    created = insert_parties(
        uow,
        clock,
        [
            NewParty(group[0].name, contacts=[one for row in group for one in row.contacts])
            for group in groups
        ],
    )
    for party, group in zip(created, groups, strict=True):
        ids.update((row.number, party.id) for row in group)
    result.people = len(created)
    return ids


def _fill_flat(
    uow: SocietyUnitOfWork,
    clock: Clock,
    unit_id: uuid.UUID,
    group: list[Row],
    ids: dict[int, uuid.UUID],
    result: Imported,
) -> None:
    owners = [row for row in group if row.part == "owner"]
    insert_ownership(
        uow,
        clock,
        unit_id,
        NewOwnership(
            [
                Share(ids[row.number], row.share.numerator, row.share.denominator)
                if row.share
                else Share(ids[row.number])
                for row in owners
            ],
            ids[owners[0].number],
            owners[0].since,
            LegalBasis.UNKNOWN,
        ),
    )
    result.owners += len(owners)
    members = [
        (row.holder_order or position, row, _class(row, position))
        for position, row in enumerate(_members(owners), 1)
    ]
    for order, row, member_class in members:
        insert_member(
            uow,
            clock,
            unit_id,
            NewMember(ids[row.number], member_class, row.register_number or "", order, row.since),
        )
    result.members += len(members)
    certificate = next((row for row in owners if row.certificate_number), None)
    if certificate:
        holders = [ids[row.number] for _, row, _ in sorted(members, key=lambda one: one[0])]
        insert_certificate(
            uow,
            clock,
            unit_id,
            NewCertificate(
                certificate.certificate_number or "",
                certificate.certificate_shares or 0,
                holders,
                certificate.since,
            ),
        )
        result.certificates += 1

    tenants = [row for row in group if row.part == "tenant"]
    heads = tenants or [row for row in owners if row.lives_here]
    if not heads:
        result.empty_flats += 1
        return
    together = Relationship.CO_TENANT if tenants else Relationship.CO_OWNER
    others = [NewOccupant(ids[row.number], together) for row in heads[1:]]
    others += [
        NewOccupant(ids[row.number], row.relationship) for row in group if row.part == "family"
    ]
    insert_occupancy(
        uow,
        clock,
        unit_id,
        NewOccupancy(
            OccupancyKind.LET if tenants else OccupancyKind.OWNER,
            ids[heads[0].number],
            heads[0].since,
            others=others,
        ),
    )
    if tenants:
        result.let_flats += 1
    else:
        result.owner_occupied_flats += 1
