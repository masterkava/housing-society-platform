"""Committees and their offices. One person proposes a holder, and another agrees."""

import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import func, select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid, NotFound, PermissionDenied
from app.core.records import created, dated, end_row, get_row, holds_on, touch
from app.modules.audit.public import Change, record_audit
from app.modules.committee.domain.offices import (
    SINGLE_SEATS,
    HoldingKind,
    Office,
    TermBasis,
    approvers_of,
)
from app.modules.committee.infrastructure.tables import OfficeHolding, Term
from app.modules.identity.public import require_recent_second_factor
from app.modules.people.public import (
    KnownParty,
    all_ids_of,
    known_parties,
    my_party_ids,
    require_parties,
    who_sign_in,
)
from app.modules.platform.public import SocietyStatus, read_status
from app.shared.dates import india_date

READ_COMMITTEE = "committee.directory.read"
READ_HOLDINGS = "committee.holding.read"
PROPOSE_HOLDING = "committee.holding.create"
DECIDE_HOLDING = "committee.holding.approve"
# For every office except the chairman's.
DECIDE_AS_CHAIRMAN = "committee.holding.confirm"
END_HOLDING = "committee.holding.cancel"
MANAGE_TERMS = "committee.term.manage"


class SeatTaken(Conflict):
    code = "committee.seat_taken"
    title = "Somebody else holds this office in that time"


class AlreadyHolds(Conflict):
    code = "committee.already_holds"
    title = "This person already holds the office, or was already proposed for it"


class SecondPersonNeeded(PermissionDenied):
    code = "committee.second_person_needed"
    title = "Somebody other than the proposer and the person concerned must decide"


class NotOpen(Conflict):
    code = "committee.holding_not_open"
    title = "This is no longer in a state that allows this"


class LastOfficeHolder(Conflict):
    code = "committee.last_office_holder"
    title = "Nobody could agree to a new committee. Record the successor first"


class TermKnown(Conflict):
    code = "committee.term_known"
    title = "A committee that starts on this day is recorded already"


@dataclass(frozen=True)
class NewHolding:
    term_id: uuid.UUID
    party_id: uuid.UUID
    office: Office
    kind: HoldingKind
    since: date
    until: date | None
    reason: str


@dataclass(frozen=True)
class TermDetails:
    starts_on: date
    planned_end: date | None
    basis: TermBasis
    document: str | None


@dataclass(frozen=True)
class Committee:
    terms: Sequence[Term]
    holdings: Sequence[OfficeHolding]
    people: Mapping[uuid.UUID, KnownParty]
    # Those among them who have a login. Without one an office gives no access.
    signing_in: Collection[uuid.UUID]


def read_committee(uow: SocietyUnitOfWork, clock: Clock) -> Committee:
    """Who is in office today. Every member of the society may know."""
    uow.authorise(READ_COMMITTEE)
    rows = uow.session.scalars(
        select(OfficeHolding).where(
            holds_on(OfficeHolding, uow.society_id, india_date(clock.now())),
            OfficeHolding.status == "approved",
        )
    ).all()
    return _committee(uow, rows)


def list_holdings(uow: SocietyUnitOfWork) -> Committee:
    """All committees with proposals and past holders. There are a few dozen in many years."""
    uow.authorise(READ_HOLDINGS)
    rows = uow.session.scalars(
        select(OfficeHolding).where(
            OfficeHolding.society_id == uow.society_id, OfficeHolding.superseded_at.is_(None)
        )
    ).all()
    return _committee(uow, rows)


def _committee(uow: SocietyUnitOfWork, rows: Sequence[OfficeHolding]) -> Committee:
    order = {office: place for place, office in enumerate(Office)}
    terms = uow.session.scalars(
        select(Term).where(Term.society_id == uow.society_id).order_by(Term.starts_on.desc())
    ).all()
    ids = {row.party_id for row in rows}
    people = known_parties(uow, ids)
    return Committee(
        terms,
        sorted(
            rows, key=lambda row: (order[Office(row.office)], people[row.party_id].display_name)
        ),
        people,
        who_sign_in(uow, ids),
    )


# Terms


def add_term(uow: SocietyUnitOfWork, clock: Clock, new: TermDetails) -> Term:
    uow.authorise(MANAGE_TERMS)
    uow.lock("committee")
    _check_term(uow, new)
    row = Term(**created(uow, clock), **_values(new))
    uow.session.add(row)
    uow.session.flush()
    _audit(uow, clock, "term.recorded", "committee.term", row.id, {"starts": str(new.starts_on)})
    return row


def change_term(
    uow: SocietyUnitOfWork, clock: Clock, term_id: uuid.UUID, based_on: int, new: TermDetails
) -> Term:
    uow.authorise(MANAGE_TERMS)
    uow.lock("committee")
    row = get_row(uow, Term, term_id, lock=True)
    _check_term(uow, new, row.id)
    touch(uow, clock, row, based_on)
    for name, value in _values(new).items():
        setattr(row, name, value)
    _audit(uow, clock, "term.changed", "committee.term", row.id, {"starts": str(new.starts_on)})
    return row


def _values(new: TermDetails) -> dict[str, Any]:
    return {
        "starts_on": new.starts_on,
        "planned_end": new.planned_end,
        "basis": new.basis,
        "document": new.document,
    }


def _check_term(uow: SocietyUnitOfWork, new: TermDetails, own: uuid.UUID | None = None) -> None:
    if new.planned_end is not None and new.planned_end <= new.starts_on:
        raise Invalid(fields=[FieldError("body.planned_end", "before_start", "Choose a later day")])
    same = uow.session.scalar(
        select(Term.id).where(Term.society_id == uow.society_id, Term.starts_on == new.starts_on)
    )
    if same not in (None, own):
        raise TermKnown


# Holders


def propose_holding(uow: SocietyUnitOfWork, clock: Clock, new: NewHolding) -> OfficeHolding:
    """Somebody may propose themselves, but then another person must always agree."""
    uow.authorise(PROPOSE_HOLDING)
    require_recent_second_factor(uow, clock)
    uow.lock("committee")
    get_row(uow, Term, new.term_id)
    require_parties(uow, [new.party_id])
    if new.kind is HoldingKind.ACTING and new.until is None:
        raise Invalid(fields=[FieldError("body.until", "end_needed", "Until when?")])
    values = dated(uow, clock, new.since, new.until)
    same = all_ids_of(uow.session, uow.society_id, [new.party_id])
    if _overlapping(uow, values["period"], new.office, same):
        raise AlreadyHolds
    founding = _is_founding(uow, clock, new.office) and not same & set(my_party_ids(uow))
    if founding:
        _make_room(uow, clock, new.office, new.kind, new.since, values["period"], new.reason)
    row = OfficeHolding(
        **values,
        term_id=new.term_id,
        party_id=new.party_id,
        office=new.office,
        kind=new.kind,
        status="approved" if founding else "proposed",
        reason=new.reason,
    )
    uow.session.add(row)
    uow.session.flush()
    _audit_holding(uow, clock, "started" if founding else "proposed", row, new.reason)
    return row


def _is_founding(uow: SocietyUnitOfWork, clock: Clock, office: Office) -> bool:
    """A new society has nobody who could agree to its first offices.

    This ends for each office as soon as somebody with a login can approve it, and for all when the
    platform activates the society.
    """
    if read_status(uow.session, uow.society_id) is not SocietyStatus.ONBOARDING:
        return False
    holders = uow.session.scalars(
        select(OfficeHolding.party_id).where(
            holds_on(OfficeHolding, uow.society_id, india_date(clock.now())),
            OfficeHolding.status == "approved",
            OfficeHolding.office.in_(approvers_of(office)),
        )
    ).all()
    return not who_sign_in(uow, holders)


def decide_holding(
    uow: SocietyUnitOfWork, clock: Clock, holding_id: uuid.UUID, *, approve: bool, reason: str
) -> OfficeHolding:
    """An approved successor takes over on their first day. The predecessor's time ends there."""
    uow.authorise(DECIDE_HOLDING)
    uow.lock("committee")
    row = get_row(uow, OfficeHolding, holding_id, lock=True)
    office, actor = Office(row.office), uow.context.actor.user_id
    if office is not Office.CHAIRMAN:
        uow.authorise(DECIDE_AS_CHAIRMAN)
    if row.status != "proposed":
        raise NotOpen
    about_me = set(my_party_ids(uow)) & all_ids_of(uow.session, uow.society_id, [row.party_id])
    if row.created_by == actor or about_me:
        raise SecondPersonNeeded
    if approve:
        require_recent_second_factor(uow, clock)
        since = row.period.lower or date.min
        _make_room(uow, clock, office, HoldingKind(row.kind), since, row.period, reason)
    row.status = "approved" if approve else "rejected"
    row.decided_by, row.decided_at = actor, clock.now()
    uow.session.flush()
    _audit_holding(uow, clock, "started" if approve else "rejected", row, reason)
    return row


def _make_room(
    uow: SocietyUnitOfWork,
    clock: Clock,
    office: Office,
    kind: HoldingKind,
    since: date,
    period: Any,
    reason: str,
) -> None:
    if office not in SINGLE_SEATS:
        return
    for other in _overlapping(uow, period, office, status=("approved",)):
        # Somebody acting fills an empty seat only.
        if kind is HoldingKind.ACTING or (other.period.lower or date.min) >= since:
            raise SeatTaken
        end_row(clock, other, since)
        other.end_reason = reason
        _audit_holding(uow, clock, "ended", other, reason)
    uow.session.flush()


def _overlapping(
    uow: SocietyUnitOfWork,
    period: Any,
    office: Office,
    party_ids: Collection[uuid.UUID] | None = None,
    status: Sequence[str] = ("proposed", "approved"),
) -> Sequence[OfficeHolding]:
    query = select(OfficeHolding).where(
        OfficeHolding.society_id == uow.society_id,
        OfficeHolding.superseded_at.is_(None),
        OfficeHolding.office == office,
        OfficeHolding.status.in_(status),
        OfficeHolding.period.overlaps(period),
    )
    if party_ids is not None:
        query = query.where(OfficeHolding.party_id.in_(party_ids))
    return uow.session.scalars(query).all()


def end_holding(
    uow: SocietyUnitOfWork, clock: Clock, holding_id: uuid.UUID, day: date | None, reason: str
) -> OfficeHolding:
    """Withdraws a proposal, or ends an office on that day. Without a day it ends today."""
    uow.authorise(END_HOLDING)
    uow.lock("committee")
    row = get_row(uow, OfficeHolding, holding_id, lock=True)
    today = india_date(clock.now())
    if row.superseded_at is not None:
        raise NotFound
    if row.status == "proposed":
        row.status, row.end_reason = "withdrawn", reason
        _audit_holding(uow, clock, "withdrawn", row, reason)
        return row
    if row.status != "approved" or (row.period.upper is not None and row.period.upper <= today):
        raise NotOpen
    if row.period.lower is not None and row.period.lower > today and day is None:
        row.superseded_at = clock.now()
    else:
        end_row(clock, row, day or today)
    row.end_reason = reason
    uow.session.flush()
    _require_office_holder(uow, today)
    _audit_holding(uow, clock, "ended", row, reason)
    return row


def _require_office_holder(uow: SocietyUnitOfWork, today: date) -> None:
    """One who can agree to a new chairman, and whose time has no end yet."""
    if read_status(uow.session, uow.society_id) is SocietyStatus.ONBOARDING:
        return
    left = uow.session.scalars(
        select(OfficeHolding.party_id).where(
            holds_on(OfficeHolding, uow.society_id, today),
            OfficeHolding.status == "approved",
            OfficeHolding.office.in_(SINGLE_SEATS),
            func.upper_inf(OfficeHolding.period),
        )
    ).all()
    if not who_sign_in(uow, left):
        raise LastOfficeHolder


# Helpers


def _audit_holding(
    uow: SocietyUnitOfWork, clock: Clock, what: str, row: OfficeHolding, reason: str
) -> None:
    changes = {"office": row.office, "since": str(row.period.lower)}
    _audit(
        uow, clock, f"holding.{what}", "committee.office_holding", row.id, changes, reason=reason
    )


def _audit(
    uow: SocietyUnitOfWork,
    clock: Clock,
    what: str,
    object_type: str,
    object_id: uuid.UUID,
    changes: Mapping[str, str],
    reason: str | None = None,
) -> None:
    record_audit(
        uow,
        clock,
        action=f"committee.{what}",
        object_type=object_type,
        object_id=object_id,
        changes={name: Change(None, value) for name, value in changes.items()},
        reason=reason,
    )
