"""Dated rights to act for somebody else."""

import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid, PermissionDenied
from app.core.paging import id_from_cursor
from app.core.records import get_row
from app.modules.access.public import accounts_of
from app.modules.audit.public import Change, record_audit
from app.modules.identity.public import require_recent_second_factor
from app.modules.people.application.parties import (
    known_parties,
    my_party_ids,
    require_parties,
)
from app.modules.people.domain.people import Basis, Power
from app.modules.people.infrastructure.tables import Representation
from app.shared.dates import india_date
from app.shared.identifiers import new_id
from app.shared.pagination import Page, encode_cursor

READ_REPRESENTATIONS = "people.representation.read"
PROPOSE_REPRESENTATION = "people.representation.create"
DECIDE_REPRESENTATION = "people.representation.approve"


class NotOpen(Conflict):
    code = "people.representation_not_open"
    title = "This is no longer in a state that allows this"


class SecondPersonNeeded(PermissionDenied):
    code = "people.second_person_needed"
    title = "Somebody else must decide about this"


@dataclass(frozen=True)
class NewRepresentation:
    representative_id: uuid.UUID
    represented_id: uuid.UUID
    basis: Basis
    powers: Collection[Power]
    document: str
    valid_from: date
    valid_until: date | None


def list_representations(
    uow: SocietyUnitOfWork, *, limit: int, cursor: str | None = None
) -> Page[Representation]:
    """Newest first."""
    uow.authorise(READ_REPRESENTATIONS)
    query = select(Representation).where(Representation.society_id == uow.society_id)
    if cursor is not None:
        query = query.where(Representation.id < id_from_cursor(cursor))
    rows = uow.session.scalars(query.order_by(Representation.id.desc()).limit(limit + 1)).all()
    page = rows[:limit]
    return Page(page, encode_cursor(page[-1].id) if len(rows) > limit else None)


def propose_representation(
    uow: SocietyUnitOfWork, clock: Clock, new: NewRepresentation
) -> Representation:
    uow.authorise(PROPOSE_REPRESENTATION)
    if new.representative_id == new.represented_id:
        raise Invalid(
            fields=[FieldError("body.represented_id", "same_party", "Choose somebody else")]
        )
    if new.valid_until is not None and new.valid_until <= new.valid_from:
        raise Invalid(fields=[FieldError("body.valid_until", "before_start", "Choose a later day")])
    require_parties(uow, {new.representative_id, new.represented_id})
    row = Representation(
        id=new_id(),
        society_id=uow.society_id,
        representative_id=new.representative_id,
        represented_id=new.represented_id,
        basis=new.basis,
        powers=sorted(set(new.powers)),
        document=new.document,
        period=Range(new.valid_from, new.valid_until),
        status="proposed",
        proposed_by=uow.context.actor.user_id,
        proposed_at=clock.now(),
    )
    uow.session.add(row)
    uow.session.flush()
    _audit(uow, clock, row, "proposed")
    return row


def decide_representation(
    uow: SocietyUnitOfWork, clock: Clock, row_id: uuid.UUID, *, approve: bool, reason: str
) -> Representation:
    uow.authorise(DECIDE_REPRESENTATION)
    row = get_row(uow, Representation, row_id, lock=True)
    if row.status != "proposed":
        raise NotOpen
    involved = {row.representative_id, row.represented_id}
    if row.proposed_by == uow.context.actor.user_id or involved & set(my_party_ids(uow)):
        raise SecondPersonNeeded
    if approve:
        require_recent_second_factor(uow, clock)
    row.status = "active" if approve else "rejected"
    row.decided_by, row.decided_at = uow.context.actor.user_id, clock.now()
    _audit(uow, clock, row, "approved" if approve else "rejected", reason)
    return row


def end_representation(
    uow: SocietyUnitOfWork, clock: Clock, row_id: uuid.UUID, reason: str
) -> Representation:
    uow.authorise(PROPOSE_REPRESENTATION)
    row = get_row(uow, Representation, row_id, lock=True)
    if row.status not in ("proposed", "active"):
        raise NotOpen
    row.status, row.ended_at = "ended", clock.now()
    _audit(uow, clock, row, "ended", reason)
    return row


def represented_by(
    session: Session, clock: Clock, society_id: uuid.UUID, party_ids: Collection[uuid.UUID]
) -> Sequence[Representation]:
    """Those for whom one of these may act today."""
    return session.scalars(
        select(Representation).where(
            Representation.society_id == society_id,
            Representation.representative_id.in_(party_ids),
            Representation.status == "active",
            Representation.period.contains(india_date(clock.now())),
        )
    ).all()


def logins_of(
    uow: SocietyUnitOfWork, clock: Clock, party_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, set[uuid.UUID]]:
    """The accounts through which these parties can be told something: their own, and those of
    whoever may act for them today. A party without any is left out."""
    acting = uow.session.execute(
        select(Representation.represented_id, Representation.representative_id).where(
            Representation.society_id == uow.society_id,
            Representation.status == "active",
            Representation.period.contains(india_date(clock.now())),
        )
    ).all()
    people = known_parties(uow, {*party_ids, *(one for row in acting for one in row)})
    accounts = accounts_of(uow, {one.membership_id for one in people.values() if one.membership_id})
    # By the record in use, because somebody may have been entered twice.
    own = {one.id: accounts.get(one.membership_id) for one in people.values() if one.membership_id}
    found: dict[uuid.UUID, set[uuid.UUID]] = {}
    for party_id in party_ids:
        if party_id not in people:
            continue
        current = people[party_id].id
        through = {current} | {
            people[row.representative_id].id
            for row in acting
            if people[row.represented_id].id == current
        }
        if logins := {login for one in through if (login := own.get(one))}:
            found[party_id] = logins
    return found


def _audit(
    uow: SocietyUnitOfWork, clock: Clock, row: Representation, what: str, reason: str | None = None
) -> None:
    record_audit(
        uow,
        clock,
        action=f"people.representation.{what}",
        object_type="people.representation",
        object_id=row.id,
        changes={"powers": Change(None, ", ".join(row.powers))},
        reason=reason,
    )
