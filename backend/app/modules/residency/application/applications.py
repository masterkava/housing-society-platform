"""Tenant applications. An owner asks, the office checks, and the secretary decides."""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import select

from app.core.access import Scope
from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid, NotFound
from app.core.paging import id_from_cursor
from app.core.records import created, touch
from app.modules.audit.public import Change, record_audit
from app.modules.identity.public import ContactKind, ProtectedContact
from app.modules.people.public import (
    NewParty,
    find_by_contacts,
    insert_parties,
)
from app.modules.property.public import (
    NewLease,
    NewOccupancy,
    NewOccupant,
    OccupancyKind,
    PoliceCheck,
    Relationship,
    current_ownership,
    end_occupancy,
    insert_occupancy,
    my_tenures,
    refuse_own,
)
from app.modules.residency.domain.lifecycle import (
    CHANGEABLE,
    OPEN,
    CheckKind,
    CheckState,
    Status,
    may_follow,
)
from app.modules.residency.infrastructure.tables import (
    Application,
    ApplicationStep,
    VerificationCheck,
)
from app.modules.society.public import KnownUnit, current_unit, known_units
from app.shared.identifiers import new_id
from app.shared.labels import sort_key
from app.shared.pagination import Page, encode_cursor

CREATE = "residency.application.create"
READ = "residency.application.read"
READ_OWN = "residency.own.read"
CONFIRM = "residency.application.confirm"
PROCESS = "residency.application.process"
DECIDE = "residency.application.approve"


class NoOwner(Conflict):
    code = "residency.no_owner"
    title = "Record the owner of this flat first"


class NotNow(Conflict):
    code = "residency.not_now"
    title = "The application is no longer in a state that allows this"


class OwnerChanged(Conflict):
    code = "residency.owner_changed"
    title = "The flat was sold. The new owner needs a new application"


class ChecksOpen(Conflict):
    code = "residency.checks_open"
    title = "Some checks are not finished"


@dataclass(frozen=True)
class Applicant:
    name: str
    relationship: Relationship
    # None keeps the contact that is there, when somebody of this name is in the application.
    contacts: Sequence[ProtectedContact] | None = field(default=None, repr=False)


@dataclass(frozen=True)
class Details:
    kind: OccupancyKind
    starts_on: date
    ends_on: date
    agreement: str | None
    children_count: int
    people: Sequence[Applicant]


@dataclass(frozen=True)
class ApplicationDetail:
    row: Application
    unit: KnownUnit
    checks: Sequence[VerificationCheck]
    steps: Sequence[ApplicationStep]


# Reading


def list_applications(
    uow: SocietyUnitOfWork, *, only_open: bool, limit: int, cursor: str | None = None
) -> Page[tuple[Application, KnownUnit]]:
    """For the office, newest first. Drafts are left out."""
    uow.authorise(READ)
    query = select(Application).where(Application.society_id == uow.society_id)
    if only_open:
        query = query.where(Application.status.in_(OPEN - {Status.DRAFT}))
    else:
        query = query.where(Application.status != Status.DRAFT)
    if cursor is not None:
        query = query.where(Application.id < id_from_cursor(cursor))
    rows = uow.session.scalars(query.order_by(Application.id.desc()).limit(limit + 1)).all()
    page = rows[:limit]
    return Page(_with_units(uow, page), encode_cursor(page[-1].id) if len(rows) > limit else None)


def list_own_applications(
    uow: SocietyUnitOfWork, clock: Clock
) -> list[tuple[Application, KnownUnit]]:
    """Of the flats that the person owns now, or looks after for an owner."""
    uow.authorise(READ_OWN)
    rows = uow.session.scalars(
        select(Application)
        .where(
            Application.society_id == uow.society_id,
            Application.tenure_id.in_(my_tenures(uow, clock, CREATE)),
        )
        .order_by(Application.id.desc())
        .limit(100)
    ).all()
    return _with_units(uow, rows)


def _with_units(
    uow: SocietyUnitOfWork, rows: Sequence[Application]
) -> list[tuple[Application, KnownUnit]]:
    units = known_units(uow, {row.unit_id for row in rows})
    return [(row, units[row.unit_id]) for row in rows]


def read_application(
    uow: SocietyUnitOfWork, clock: Clock, application_id: uuid.UUID
) -> ApplicationDetail:
    return _detail(uow, _load(uow, clock, application_id, READ))


def _detail(uow: SocietyUnitOfWork, row: Application) -> ApplicationDetail:
    checks = uow.session.scalars(
        select(VerificationCheck).where(
            VerificationCheck.society_id == uow.society_id,
            VerificationCheck.application_id == row.id,
        )
    ).all()
    steps = uow.session.scalars(
        select(ApplicationStep)
        .where(
            ApplicationStep.society_id == uow.society_id, ApplicationStep.application_id == row.id
        )
        .order_by(ApplicationStep.id)
    ).all()
    order = list(CheckKind)
    return ApplicationDetail(
        row,
        known_units(uow, [row.unit_id])[row.unit_id],
        sorted(checks, key=lambda check: order.index(CheckKind(check.kind))),
        steps,
    )


def _load(
    uow: SocietyUnitOfWork, clock: Clock, application_id: uuid.UUID, permission: str
) -> Application:
    """The office may touch all of them. An owner may touch those of their own time as owner. An
    unknown one is refused like a foreign one."""
    row = uow.session.scalar(
        select(Application)
        .where(Application.society_id == uow.society_id, Application.id == application_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    uow.authorise(permission, Scope("unit", row.unit_id if row else application_id))
    if row is None:
        raise NotFound
    if not uow.may(permission) and row.tenure_id not in my_tenures(uow, clock, CREATE):
        raise NotFound
    return row


# Asking


def apply_for_tenant(
    uow: SocietyUnitOfWork, clock: Clock, unit_id: uuid.UUID, new: Details, *, hand_in: bool
) -> ApplicationDetail:
    uow.authorise(CREATE, Scope("unit", unit_id))
    current_unit(uow, unit_id)
    owned = current_ownership(uow, clock, unit_id)
    if owned is None:
        raise NoOwner
    row = Application(
        **created(uow, clock),
        unit_id=unit_id,
        tenure_id=owned.tenure_id,
        status=Status.DRAFT,
        **_values(new, []),
    )
    uow.session.add(row)
    uow.session.flush()
    _record(uow, clock, row, None)
    if hand_in:
        _hand_in(uow, clock, row)
    return _detail(uow, row)


def change_application(
    uow: SocietyUnitOfWork, clock: Clock, application_id: uuid.UUID, based_on: int, new: Details
) -> ApplicationDetail:
    """Before it is handed in, and while the office waits for an answer."""
    row = _load(uow, clock, application_id, CREATE)
    if row.status not in CHANGEABLE:
        raise NotNow
    touch(uow, clock, row, based_on)
    for name, value in _values(new, row.people).items():
        setattr(row, name, value)
    uow.session.flush()
    return _detail(uow, row)


def _values(new: Details, before: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    if new.ends_on <= new.starts_on:
        raise Invalid(fields=[FieldError("body.ends_on", "before_start", "Choose a later day")])
    names = [sort_key(person.name) for person in new.people]
    if len(set(names)) < len(names):
        raise Invalid(fields=[FieldError("body.people", "person_twice", "Name everybody once")])
    known = {sort_key(person["name"]): person["contacts"] for person in before}
    return {
        "kind": new.kind,
        "starts_on": new.starts_on,
        "ends_on": new.ends_on,
        "agreement": new.agreement,
        "children_count": new.children_count,
        "people": [
            {
                "name": person.name,
                "relationship": person.relationship,
                "contacts": known.get(name, [])
                if person.contacts is None
                else [
                    {"kind": one.kind, "hash": one.hash, "encrypted": one.encrypted}
                    for one in person.contacts
                ],
            }
            for name, person in zip(names, new.people, strict=True)
        ],
    }


def hand_in(uow: SocietyUnitOfWork, clock: Clock, application_id: uuid.UUID) -> ApplicationDetail:
    """Also answers a question of the office."""
    row = _load(uow, clock, application_id, CREATE)
    if row.status not in CHANGEABLE:
        raise NotNow
    _hand_in(uow, clock, row)
    return _detail(uow, row)


def _hand_in(uow: SocietyUnitOfWork, clock: Clock, row: Application) -> None:
    if not _has_contact(row):
        raise Invalid(
            fields=[FieldError("body.people.0.phone", "missing", "How can we reach the tenant?")]
        )
    # Whoever may confirm for the owner has done so by handing it in.
    if row.tenure_id in my_tenures(uow, clock, CONFIRM):
        row.confirmed_at = row.confirmed_at or clock.now()
    if row.confirmed_at is None:
        _move(uow, clock, row, Status.SUBMITTED)
    else:
        _begin_checks(uow, clock, row)


def _has_contact(row: Application) -> bool:
    return bool(row.people[0]["contacts"])


def confirm_for_owner(
    uow: SocietyUnitOfWork, clock: Clock, application_id: uuid.UUID, document: str | None
) -> ApplicationDetail:
    """By the owner, or by the office, which must name the owner's letter."""
    row = _load(uow, clock, application_id, CONFIRM)
    if row.status != Status.SUBMITTED:
        raise NotNow
    _require_same_owner(uow, clock, row)
    if row.tenure_id not in my_tenures(uow, clock, CONFIRM):
        if document is None:
            raise Invalid(
                fields=[FieldError("body.document", "missing", "Which letter of the owner?")]
            )
        row.confirmation_document = document
    row.confirmed_at = clock.now()
    _begin_checks(uow, clock, row)
    return _detail(uow, row)


def _begin_checks(uow: SocietyUnitOfWork, clock: Clock, row: Application) -> None:
    first_time = row.status in (Status.DRAFT, Status.SUBMITTED)
    _move(uow, clock, row, Status.UNDER_VERIFICATION)
    if first_time:
        uow.session.add_all(
            VerificationCheck(
                id=new_id(),
                society_id=uow.society_id,
                application_id=row.id,
                kind=kind,
                state=CheckState.PENDING,
                updated_at=clock.now(),
            )
            for kind in CheckKind
        )
        uow.session.flush()


def withdraw_application(
    uow: SocietyUnitOfWork, clock: Clock, application_id: uuid.UUID, reason: str
) -> ApplicationDetail:
    row = _load(uow, clock, application_id, CREATE)
    _move(uow, clock, row, Status.WITHDRAWN, reason)
    return _detail(uow, row)


# The office


def ask_for_more(
    uow: SocietyUnitOfWork, clock: Clock, application_id: uuid.UUID, question: str
) -> ApplicationDetail:
    row = _for_office(uow, application_id, PROCESS)
    _move(uow, clock, row, Status.INFO_REQUESTED, question)
    return _detail(uow, row)


def record_check(
    uow: SocietyUnitOfWork,
    clock: Clock,
    application_id: uuid.UUID,
    kind: CheckKind,
    state: CheckState,
    note: str | None,
) -> ApplicationDetail:
    row = _for_office(uow, application_id, PROCESS)
    if row.status not in (Status.UNDER_VERIFICATION, Status.INFO_REQUESTED):
        raise NotNow
    if state is CheckState.WAIVED and note is None:
        raise Invalid(fields=[FieldError("body.note", "missing", "Why is it not needed?")])
    check = uow.session.scalars(
        select(VerificationCheck).where(
            VerificationCheck.society_id == uow.society_id,
            VerificationCheck.application_id == row.id,
            VerificationCheck.kind == kind,
        )
    ).one()
    check.state, check.note = state, note
    check.updated_at, check.updated_by = clock.now(), uow.context.actor.user_id
    uow.session.flush()
    _audit(uow, clock, row, f"check_{state}", None, {"check": Change(None, kind)})
    return _detail(uow, row)


def approve_application(
    uow: SocietyUnitOfWork, clock: Clock, application_id: uuid.UUID, reason: str
) -> ApplicationDetail:
    """Enters the tenant in the registers. Their access starts on the first day of the lease."""
    row = _for_office(uow, application_id, DECIDE)
    if row.status != Status.UNDER_VERIFICATION:
        raise NotNow
    _require_same_owner(uow, clock, row)
    _refuse_own_flat(uow, clock, row)
    detail = _detail(uow, row)
    states = {check.kind: check.state for check in detail.checks}
    if CheckState.PENDING in states.values():
        raise ChecksOpen
    people = _enter_people(uow, clock, row)
    police = states[CheckKind.POLICE] == CheckState.DONE
    refuse_own(uow, people)
    current_unit(uow, row.unit_id, lock=True)
    occupancy = insert_occupancy(
        uow,
        clock,
        row.unit_id,
        NewOccupancy(
            OccupancyKind(row.kind),
            people[0],
            row.starts_on,
            children_count=row.children_count,
            others=[
                NewOccupant(party_id, Relationship(person["relationship"]))
                for party_id, person in zip(people[1:], row.people[1:], strict=True)
            ],
            lease=NewLease(
                row.starts_on,
                row.ends_on,
                row.agreement,
                PoliceCheck.VERIFIED if police else PoliceCheck.NOT_STARTED,
            ),
        ),
    )
    row.occupancy_id = occupancy.id
    _move(uow, clock, row, Status.APPROVED, reason)
    return _detail(uow, row)


def _enter_people(uow: SocietyUnitOfWork, clock: Clock, row: Application) -> list[uuid.UUID]:
    """Somebody with the same name and number is in the register already."""
    contacts = [
        [
            ProtectedContact(ContactKind(one["kind"]), one["hash"], one["encrypted"])
            for one in person["contacts"]
        ]
        for person in row.people
    ]
    known = find_by_contacts(uow, {one.hash for group in contacts for one in group})
    ids = []
    for person, group in zip(row.people, contacts, strict=True):
        name = sort_key(person["name"])
        found = next((known[one.hash, name] for one in group if (one.hash, name) in known), None)
        if found is None:
            (party,) = insert_parties(uow, clock, [NewParty(person["name"], contacts=group)])
            found = party.id
        ids.append(found)
    return ids


def reject_application(
    uow: SocietyUnitOfWork, clock: Clock, application_id: uuid.UUID, reason: str
) -> ApplicationDetail:
    row = _for_office(uow, application_id, DECIDE)
    _refuse_own_flat(uow, clock, row)
    _move(uow, clock, row, Status.REJECTED, reason)
    return _detail(uow, row)


def record_move_in(
    uow: SocietyUnitOfWork, clock: Clock, application_id: uuid.UUID, day: date, note: str | None
) -> ApplicationDetail:
    """That they came. The occupancy keeps the dates of the agreement."""
    row = _for_office(uow, application_id, PROCESS)
    if day < row.starts_on:
        raise Invalid(fields=[FieldError("body.on", "before_start", "Choose a later day")])
    _move(uow, clock, row, Status.MOVED_IN, note)
    row.moved_in_on = day
    return _detail(uow, row)


def record_no_show(
    uow: SocietyUnitOfWork, clock: Clock, application_id: uuid.UUID, reason: str
) -> ApplicationDetail:
    """Nobody moved in, so the occupancy never held."""
    row = _for_office(uow, application_id, PROCESS)
    if row.status != Status.APPROVED or row.occupancy_id is None:
        raise NotNow
    end_occupancy(uow, clock, row.occupancy_id, row.starts_on, reason)
    _move(uow, clock, row, Status.LAPSED, reason)
    return _detail(uow, row)


# Helpers


def _for_office(uow: SocietyUnitOfWork, application_id: uuid.UUID, permission: str) -> Application:
    uow.authorise(permission)
    row = uow.session.scalar(
        select(Application)
        .where(Application.society_id == uow.society_id, Application.id == application_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise NotFound
    return row


def _require_same_owner(uow: SocietyUnitOfWork, clock: Clock, row: Application) -> None:
    owned = current_ownership(uow, clock, row.unit_id)
    if owned is None or owned.tenure_id != row.tenure_id:
        raise OwnerChanged


def _refuse_own_flat(uow: SocietyUnitOfWork, clock: Clock, row: Application) -> None:
    owned = current_ownership(uow, clock, row.unit_id)
    if owned is not None:
        refuse_own(uow, owned.owners)


def _move(
    uow: SocietyUnitOfWork, clock: Clock, row: Application, to: Status, reason: str | None = None
) -> None:
    if not may_follow(Status(row.status), to):
        raise NotNow
    row.status = to
    touch(uow, clock, row, row.version)
    uow.session.flush()
    _record(uow, clock, row, reason)


def _record(uow: SocietyUnitOfWork, clock: Clock, row: Application, reason: str | None) -> None:
    uow.session.add(
        ApplicationStep(
            id=new_id(),
            society_id=uow.society_id,
            application_id=row.id,
            status=row.status,
            reason=reason,
            at=clock.now(),
            by=uow.context.actor.user_id,
        )
    )
    uow.session.flush()
    _audit(uow, clock, row, row.status, reason)


def _audit(
    uow: SocietyUnitOfWork,
    clock: Clock,
    row: Application,
    what: str,
    reason: str | None,
    changes: Mapping[str, Change] | None = None,
) -> None:
    record_audit(
        uow,
        clock,
        action=f"residency.application.{what}",
        object_type="residency.application",
        object_id=row.id,
        changes=dict(changes or {}),
        reason=reason,
    )
