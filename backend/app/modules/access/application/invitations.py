import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.context import Actor, SocietyContext
from app.core.database import SocietyUnitOfWork, UserUnitOfWork, enter_society
from app.core.errors import Conflict, NotFound
from app.core.events import Received
from app.core.paging import id_from_cursor
from app.modules.access.application.assignments import (
    appoint_first_administrator,
    has_administrator,
)
from app.modules.access.application.policy import SocietyClosed, SocietySuspended
from app.modules.access.infrastructure.tables import Invitation, SocietyMembership
from app.modules.audit.public import record_audit
from app.modules.identity.public import Contact, ContactVault, ProtectedContact, enter_own_contacts
from app.modules.platform.public import (
    AdministratorInvited,
    SocietyStatus,
    first_administrator,
    read_names,
    read_status,
)
from app.shared.identifiers import new_id
from app.shared.pagination import Page, encode_cursor

READ_INVITATIONS = "access.invitation.read"
INVITE = "access.invitation.create"
CANCEL_INVITATION = "access.invitation.cancel"

VALID_FOR = timedelta(days=14)


class AlreadyInvited(Conflict):
    code = "access.already_invited"
    title = "This contact already has an open invitation"


class InvitationClosed(Conflict):
    code = "access.invitation_closed"
    title = "This invitation is no longer open"


@dataclass(frozen=True)
class OfferedInvitation:
    """What the invited person sees."""

    id: uuid.UUID
    society_id: uuid.UUID
    society_name: str
    expires_at: datetime


def invite(
    uow: SocietyUnitOfWork, clock: Clock, vault: ContactVault, display_name: str, contact: Contact
) -> Invitation:
    """The society is not told whether the contact already has an account."""
    return invite_known(uow, clock, display_name, vault.protect(contact))


def invite_known(
    uow: SocietyUnitOfWork, clock: Clock, display_name: str, contact: ProtectedContact
) -> Invitation:
    """For a contact that the society has already recorded."""
    uow.authorise(INVITE)
    return _add(uow, clock, display_name, contact, founding=False)


def _add(
    uow: SocietyUnitOfWork,
    clock: Clock,
    display_name: str,
    contact: ProtectedContact,
    *,
    founding: bool,
) -> Invitation:
    now = clock.now()
    uow.lock(f"invitation:{contact.hash}")
    existing = uow.session.scalar(
        select(Invitation).where(
            Invitation.society_id == uow.society_id,
            Invitation.contact_hash == contact.hash,
            Invitation.status == "pending",
        )
    )
    if existing is not None:
        if existing.expires_at > now:
            raise AlreadyInvited
        _close(existing, "cancelled", now)
        uow.session.flush()
    invitation = Invitation(
        id=new_id(),
        society_id=uow.society_id,
        display_name=display_name,
        contact_kind=contact.kind,
        contact_hash=contact.hash,
        contact_encrypted=contact.encrypted,
        founding=founding,
        status="pending",
        invited_by=uow.context.actor.user_id,
        created_at=now,
        expires_at=now + VALID_FOR,
    )
    uow.session.add(invitation)
    _audit(uow, clock, invitation, "created")
    return invitation


def _close(invitation: Invitation, status: str, now: datetime) -> None:
    invitation.status = status
    invitation.closed_at = now


def _audit(uow: SocietyUnitOfWork, clock: Clock, invitation: Invitation, what: str) -> None:
    record_audit(
        uow,
        clock,
        action=f"access.invitation.{what}",
        object_type="access.invitation",
        object_id=invitation.id,
        reason="first administrator" if invitation.founding else None,
    )


def list_invitations(
    uow: SocietyUnitOfWork, *, limit: int, cursor: str | None = None
) -> Page[Invitation]:
    """Those still open, newest first. An expired one stays until it is replaced or cancelled."""
    uow.authorise(READ_INVITATIONS)
    query = select(Invitation).where(
        Invitation.society_id == uow.society_id, Invitation.status == "pending"
    )
    if cursor is not None:
        query = query.where(Invitation.id < id_from_cursor(cursor))
    rows = uow.session.scalars(query.order_by(Invitation.id.desc()).limit(limit + 1)).all()
    page = rows[:limit]
    return Page(page, encode_cursor(page[-1].id) if len(rows) > limit else None)


def cancel_invitation(uow: SocietyUnitOfWork, clock: Clock, invitation_id: uuid.UUID) -> None:
    uow.authorise(CANCEL_INVITATION)
    invitation = _locked(uow.session, uow.society_id, invitation_id)
    if invitation is None:
        raise NotFound
    if invitation.status != "pending":
        raise InvitationClosed
    _close(invitation, "cancelled", clock.now())
    _audit(uow, clock, invitation, "cancelled")


def _locked(session: Session, society_id: uuid.UUID, invitation_id: uuid.UUID) -> Invitation | None:
    return session.scalar(
        select(Invitation)
        .where(Invitation.society_id == society_id, Invitation.id == invitation_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


# The invited person


def list_offered(user: UserUnitOfWork, clock: Clock) -> list[OfferedInvitation]:
    """Invitations to any phone number or address that this person has proven."""
    hashes = enter_own_contacts(user)
    rows = user.session.scalars(
        select(Invitation)
        .where(
            Invitation.contact_hash.in_(hashes),
            Invitation.status == "pending",
            Invitation.expires_at > clock.now(),
        )
        .order_by(Invitation.id.desc())
        .limit(100)
    ).all()
    names = read_names(user.session, [row.society_id for row in rows])
    return [
        OfferedInvitation(row.id, row.society_id, names[row.society_id].name, row.expires_at)
        for row in rows
    ]


class Joined(Protocol):
    """Called in the same transaction when somebody accepts. The people module links the
    membership to the person whom the invitation was sent to."""

    def __call__(
        self,
        uow: SocietyUnitOfWork,
        clock: Clock,
        *,
        invitation_id: uuid.UUID,
        membership_id: uuid.UUID,
    ) -> None: ...


def answer_invitation(
    user: UserUnitOfWork,
    clock: Clock,
    invitation_id: uuid.UUID,
    *,
    accept: bool,
    joined: Joined,
) -> uuid.UUID:
    """The society comes from the invitation, which only a holder of the contact can see."""
    hashes = enter_own_contacts(user)
    society_id = user.session.scalar(
        select(Invitation.society_id).where(
            Invitation.id == invitation_id, Invitation.contact_hash.in_(hashes)
        )
    )
    if society_id is None:
        raise NotFound
    context = SocietyContext(society_id, Actor(user.user_id, user.session_id), user.request_id)
    uow = enter_society(user.session, context, user.access)
    invitation = _locked(uow.session, society_id, invitation_id)
    now = clock.now()
    status = read_status(uow.session, society_id)
    if status is SocietyStatus.CLOSED:
        raise SocietyClosed
    if accept and status is SocietyStatus.SUSPENDED and not (invitation and invitation.founding):
        raise SocietySuspended
    if invitation is None or invitation.status != "pending" or invitation.expires_at <= now:
        raise InvitationClosed
    _close(invitation, "accepted" if accept else "declined", now)
    _audit(uow, clock, invitation, invitation.status)
    if accept:
        membership = _join(uow, clock, invitation.display_name, user.user_id)
        if invitation.founding:
            appoint_first_administrator(uow, clock, membership)
        joined(uow, clock, invitation_id=invitation.id, membership_id=membership.id)
    return society_id


def _join(
    uow: SocietyUnitOfWork, clock: Clock, display_name: str, user_id: uuid.UUID
) -> SocietyMembership:
    now = clock.now()
    uow.lock(f"membership:{user_id}")
    membership = uow.session.scalar(
        select(SocietyMembership).where(
            SocietyMembership.society_id == uow.society_id,
            SocietyMembership.user_account_id == user_id,
        )
    )
    if membership is None:
        membership = SocietyMembership(
            id=new_id(),
            society_id=uow.society_id,
            user_account_id=user_id,
            display_name=display_name,
            started_at=now,
        )
        uow.session.add(membership)
    elif membership.ended_at is not None:
        # Roles were ended with the membership, so a returning person starts without any.
        membership.display_name = display_name
        membership.started_at = now
        membership.ended_at = membership.end_reason = None
    else:
        return membership
    uow.session.flush()
    record_audit(
        uow,
        clock,
        action="access.membership.started",
        object_type="access.society_membership",
        object_id=membership.id,
    )
    return membership


# The first administrator


class FirstAdministratorInviter:
    """Consumer of the platform's event. The platform cannot write into a society itself."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock

    def handle(self, uow: SocietyUnitOfWork, _: Received[AdministratorInvited]) -> None:
        person = first_administrator(uow.session, uow.society_id)
        if person is None or has_administrator(uow, self._clock):
            return
        now = self._clock.now()
        # A corrected contact replaces the earlier one.
        earlier = uow.session.scalars(
            select(Invitation).where(
                Invitation.society_id == uow.society_id,
                Invitation.status == "pending",
                or_(Invitation.founding, Invitation.contact_hash == person.contact.hash),
            )
        )
        for invitation in earlier:
            _close(invitation, "cancelled", now)
        uow.session.flush()
        _add(uow, self._clock, person.display_name, person.contact, founding=True)
