"""Appointing people to roles, with a second person where the rules ask for one."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import or_, select, update

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid, NotFound, PermissionDenied
from app.core.paging import id_from_cursor
from app.modules.access.application.policy import AppointedRoles, SocietySuspended, find_membership
from app.modules.access.domain.catalogue import (
    FOR_ONE_BUILDING,
    GRANT_RULES,
    OFFICES,
    SINGLE_SEAT,
    RoleKey,
)
from app.modules.access.infrastructure.tables import RoleAssignment, SocietyMembership
from app.modules.audit.public import Change, record_audit
from app.modules.identity.public import require_recent_second_factor
from app.modules.platform.public import SocietyStatus, read_status
from app.modules.society.public import require_node
from app.shared.identifiers import new_id
from app.shared.pagination import Page, encode_cursor

READ_ASSIGNMENTS = "access.assignment.read"
PROPOSE = "access.assignment.create"
DECIDE = "access.assignment.approve"
END_ASSIGNMENT = "access.assignment.cancel"
READ_MEMBERSHIPS = "access.membership.read"
END_MEMBERSHIP = "access.membership.cancel"


class NotYourAppointment(PermissionDenied):
    code = "access.appointment_not_allowed"
    title = "You may not decide about this role"


class OwnRole(PermissionDenied):
    code = "access.own_role"
    title = "Nobody can change their own roles"


class SecondPersonNeeded(PermissionDenied):
    code = "access.second_person_needed"
    title = "Somebody other than the proposer must decide"


class RoleAlreadyHeld(Conflict):
    code = "access.role_already_held"
    title = "This person already has the role, or was already proposed for it"


class SeatTaken(Conflict):
    code = "access.seat_taken"
    title = "Somebody else holds this office. End that appointment first"


class NotOpen(Conflict):
    code = "access.assignment_not_open"
    title = "This appointment is no longer in a state that allows this"


class LastAdministrator(Conflict):
    code = "access.last_administrator"
    title = "A society must always have an administrator"


@dataclass(frozen=True)
class Appointment:
    membership_id: uuid.UUID
    role: RoleKey
    reason: str
    valid_until: datetime | None = None
    node_id: uuid.UUID | None = None


def propose_assignment(uow: SocietyUnitOfWork, clock: Clock, new: Appointment) -> RoleAssignment:
    uow.authorise(PROPOSE)
    rule = GRANT_RULES.get(new.role)
    if rule is None or not rule.proposers & _my_roles(uow, clock):
        raise NotYourAppointment
    _lock_roles(uow)
    status = read_status(uow.session, uow.society_id)
    if status is SocietyStatus.SUSPENDED and new.role is not RoleKey.SOCIETY_ADMIN:
        raise SocietySuspended
    if rule.approvers:
        require_recent_second_factor(uow, clock)
    now = clock.now()
    if new.valid_until is not None and new.valid_until <= now:
        raise Invalid(fields=[FieldError("body.valid_until", "in_the_past", "Choose a later time")])
    if new.node_id is not None:
        if new.role not in FOR_ONE_BUILDING:
            raise Invalid(
                fields=[FieldError("body.node_id", "role_not_for_building", "Not for this role")]
            )
        require_node(uow, new.node_id)
    member = _member(uow, new.membership_id)
    if member.user_account_id == uow.context.actor.user_id:
        raise OwnRole
    _end_expired(uow, now)
    if _open_assignment(uow, member.id, new.role, new.node_id) is not None:
        raise RoleAlreadyHeld
    immediate = not rule.approvers or _is_founding(uow, clock, new.role, status)
    if immediate:
        _require_free_seat(uow, new.role)
    assignment = RoleAssignment(
        id=new_id(),
        society_id=uow.society_id,
        membership_id=member.id,
        role=new.role,
        node_id=new.node_id,
        status="active" if immediate else "proposed",
        reason=new.reason,
        proposed_by=uow.context.actor.user_id,
        proposed_at=now,
        valid_until=new.valid_until,
    )
    uow.session.add(assignment)
    uow.session.flush()
    _audit(uow, clock, assignment, "started" if immediate else "proposed", new.reason)
    return assignment


def _is_founding(
    uow: SocietyUnitOfWork, clock: Clock, role: RoleKey, status: SocietyStatus | None
) -> bool:
    """A new society has no office holder who could agree to its first ones.

    This ends for each office as soon as somebody can approve it, and for all when the platform
    activates the society.
    """
    return (
        role in OFFICES
        and status is SocietyStatus.ONBOARDING
        and not _holders(uow, GRANT_RULES[role].approvers, clock.now())
    )


def decide_assignment(
    uow: SocietyUnitOfWork, clock: Clock, assignment_id: uuid.UUID, *, approve: bool, reason: str
) -> RoleAssignment:
    uow.authorise(DECIDE)
    _lock_roles(uow)
    assignment = _assignment(uow, assignment_id)
    role, actor = RoleKey(assignment.role), uow.context.actor.user_id
    if not GRANT_RULES[role].approvers & _my_roles(uow, clock):
        raise NotYourAppointment
    if assignment.status != "proposed":
        raise NotOpen
    if assignment.proposed_by == actor:
        raise SecondPersonNeeded
    if _member(uow, assignment.membership_id).user_account_id == actor:
        raise OwnRole
    now = clock.now()
    if approve:
        require_recent_second_factor(uow, clock)
        status = read_status(uow.session, uow.society_id)
        if status is SocietyStatus.SUSPENDED and role is not RoleKey.SOCIETY_ADMIN:
            raise SocietySuspended
        if assignment.valid_until is not None and assignment.valid_until <= now:
            raise NotOpen
        _end_expired(uow, now)
        _require_free_seat(uow, role)
    assignment.status = "active" if approve else "rejected"
    assignment.decided_by = actor
    assignment.decided_at = now
    _audit(uow, clock, assignment, "started" if approve else "rejected", reason)
    return assignment


def end_assignment(
    uow: SocietyUnitOfWork, clock: Clock, assignment_id: uuid.UUID, reason: str
) -> None:
    """Also withdraws a proposal."""
    uow.authorise(END_ASSIGNMENT)
    _lock_roles(uow)
    assignment = _assignment(uow, assignment_id)
    if assignment.status not in ("proposed", "active"):
        raise NotOpen
    if _member(uow, assignment.membership_id).user_account_id == uow.context.actor.user_id:
        raise OwnRole
    _end(uow, clock, assignment, reason)
    _require_administrator(uow, clock)


def list_assignments(
    uow: SocietyUnitOfWork, *, limit: int, cursor: str | None = None, only_open: bool = True
) -> Page[tuple[RoleAssignment, str]]:
    """Newest first, each with the person's name."""
    uow.authorise(READ_ASSIGNMENTS)
    query = (
        select(RoleAssignment, SocietyMembership.display_name)
        .join(
            SocietyMembership,
            (SocietyMembership.society_id == RoleAssignment.society_id)
            & (SocietyMembership.id == RoleAssignment.membership_id),
        )
        .where(RoleAssignment.society_id == uow.society_id)
    )
    if only_open:
        query = query.where(RoleAssignment.status.in_(("proposed", "active")))
    if cursor is not None:
        query = query.where(RoleAssignment.id < id_from_cursor(cursor))
    rows = uow.session.execute(query.order_by(RoleAssignment.id.desc()).limit(limit + 1)).all()
    page = [(row[0], row[1]) for row in rows[:limit]]
    return Page(page, encode_cursor(page[-1][0].id) if len(rows) > limit else None)


def list_memberships(
    uow: SocietyUnitOfWork, *, limit: int, cursor: str | None = None
) -> Page[SocietyMembership]:
    """People who can act in the society now, newest first."""
    uow.authorise(READ_MEMBERSHIPS)
    query = select(SocietyMembership).where(
        SocietyMembership.society_id == uow.society_id, SocietyMembership.ended_at.is_(None)
    )
    if cursor is not None:
        query = query.where(SocietyMembership.id < id_from_cursor(cursor))
    rows = uow.session.scalars(query.order_by(SocietyMembership.id.desc()).limit(limit + 1)).all()
    page = rows[:limit]
    return Page(page, encode_cursor(page[-1].id) if len(rows) > limit else None)


def end_membership(
    uow: SocietyUnitOfWork, clock: Clock, membership_id: uuid.UUID, reason: str
) -> None:
    """The person loses all access to this society with the next request."""
    uow.authorise(END_MEMBERSHIP)
    _lock_roles(uow)
    member = _member(uow, membership_id)
    if member.user_account_id == uow.context.actor.user_id:
        raise OwnRole
    open_ones = uow.session.scalars(
        select(RoleAssignment).where(
            RoleAssignment.society_id == uow.society_id,
            RoleAssignment.membership_id == member.id,
            RoleAssignment.status.in_(("proposed", "active")),
        )
    ).all()
    for assignment in open_ones:
        _end(uow, clock, assignment, reason)
    member.ended_at = clock.now()
    member.end_reason = reason
    record_audit(
        uow,
        clock,
        action="access.membership.ended",
        object_type="access.society_membership",
        object_id=member.id,
        reason=reason,
    )
    uow.session.flush()
    _require_administrator(uow, clock)


def has_administrator(uow: SocietyUnitOfWork, clock: Clock) -> bool:
    return bool(_holders(uow, frozenset({RoleKey.SOCIETY_ADMIN}), clock.now()))


def appoint_first_administrator(
    uow: SocietyUnitOfWork, clock: Clock, member: SocietyMembership
) -> None:
    """Only for a society without one. Afterwards the ordinary rules hold."""
    _lock_roles(uow)
    if has_administrator(uow, clock):
        return
    if _open_assignment(uow, member.id, RoleKey.SOCIETY_ADMIN) is not None:
        return
    assignment = RoleAssignment(
        id=new_id(),
        society_id=uow.society_id,
        membership_id=member.id,
        role=RoleKey.SOCIETY_ADMIN,
        status="active",
        reason="first administrator",
        proposed_at=clock.now(),
    )
    uow.session.add(assignment)
    uow.session.flush()
    _audit(uow, clock, assignment, "started", assignment.reason)


# Helpers


def _lock_roles(uow: SocietyUnitOfWork) -> None:
    """One change of roles at a time in a society, so that the rules about everybody hold."""
    uow.lock("roles")


def _my_roles(uow: SocietyUnitOfWork, clock: Clock) -> frozenset[RoleKey]:
    """Roles of the whole society that the acting person holds by appointment."""
    user_id = uow.context.actor.user_id
    me = find_membership(uow.session, user_id, uow.society_id) if user_id else None
    if me is None:
        return frozenset()
    held = AppointedRoles(clock).roles_of(uow.session, uow.society_id, me.id)
    return frozenset(role.role for role in held if role.scope is None)


def _member(uow: SocietyUnitOfWork, membership_id: uuid.UUID) -> SocietyMembership:
    member = uow.session.scalar(
        select(SocietyMembership).where(
            SocietyMembership.society_id == uow.society_id,
            SocietyMembership.id == membership_id,
            SocietyMembership.ended_at.is_(None),
        )
    )
    if member is None:
        raise NotFound
    return member


def _assignment(uow: SocietyUnitOfWork, assignment_id: uuid.UUID) -> RoleAssignment:
    assignment = uow.session.scalar(
        select(RoleAssignment).where(
            RoleAssignment.society_id == uow.society_id, RoleAssignment.id == assignment_id
        )
    )
    if assignment is None:
        raise NotFound
    return assignment


def _open_assignment(
    uow: SocietyUnitOfWork,
    membership_id: uuid.UUID,
    role: RoleKey,
    node_id: uuid.UUID | None = None,
) -> RoleAssignment | None:
    return uow.session.scalar(
        select(RoleAssignment).where(
            RoleAssignment.society_id == uow.society_id,
            RoleAssignment.membership_id == membership_id,
            RoleAssignment.role == role,
            RoleAssignment.node_id.is_not_distinct_from(node_id),
            RoleAssignment.status.in_(("proposed", "active")),
        )
    )


def _holders(
    uow: SocietyUnitOfWork, roles: frozenset[RoleKey], now: datetime
) -> Sequence[uuid.UUID]:
    return uow.session.scalars(
        select(RoleAssignment.membership_id).where(
            RoleAssignment.society_id == uow.society_id,
            RoleAssignment.role.in_(roles),
            RoleAssignment.status == "active",
            or_(RoleAssignment.valid_until.is_(None), RoleAssignment.valid_until > now),
        )
    ).all()


def _end_expired(uow: SocietyUnitOfWork, now: datetime) -> None:
    """An appointment stops working at its date. Its row follows here, to make room for another."""
    uow.session.execute(
        update(RoleAssignment)
        .where(
            RoleAssignment.society_id == uow.society_id,
            RoleAssignment.status.in_(("proposed", "active")),
            RoleAssignment.valid_until <= now,
        )
        .values(status="ended", ended_at=RoleAssignment.valid_until)
    )


def _require_free_seat(uow: SocietyUnitOfWork, role: RoleKey) -> None:
    if role in SINGLE_SEAT and uow.session.scalar(
        select(RoleAssignment.id).where(
            RoleAssignment.society_id == uow.society_id,
            RoleAssignment.role == role,
            RoleAssignment.status == "active",
        )
    ):
        raise SeatTaken


def _require_administrator(uow: SocietyUnitOfWork, clock: Clock) -> None:
    """An appointment that has an end date does not count, because nobody would notice its end."""
    uow.session.flush()
    permanent = uow.session.scalar(
        select(RoleAssignment.id).where(
            RoleAssignment.society_id == uow.society_id,
            RoleAssignment.role == RoleKey.SOCIETY_ADMIN,
            RoleAssignment.status == "active",
            RoleAssignment.valid_until.is_(None),
        )
    )
    if permanent is None:
        raise LastAdministrator


def _end(uow: SocietyUnitOfWork, clock: Clock, assignment: RoleAssignment, reason: str) -> None:
    before = assignment.status
    assignment.status = "ended"
    assignment.ended_at = clock.now()
    _audit(uow, clock, assignment, "ended" if before == "active" else "withdrawn", reason)


def _audit(
    uow: SocietyUnitOfWork, clock: Clock, assignment: RoleAssignment, what: str, reason: str
) -> None:
    record_audit(
        uow,
        clock,
        action=f"access.assignment.{what}",
        object_type="access.role_assignment",
        object_id=assignment.id,
        changes={"role": Change(None, assignment.role)},
        reason=reason,
    )
