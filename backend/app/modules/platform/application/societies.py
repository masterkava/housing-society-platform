import uuid
from dataclasses import dataclass

from sqlalchemy import select, text

from app.core.access import DenyAll
from app.core.clock import Clock
from app.core.context import SYSTEM, SocietyContext
from app.core.database import enter_society
from app.core.errors import Conflict, FieldError, Invalid, NotFound
from app.core.events import publish
from app.core.paging import id_from_cursor
from app.modules.audit.public import Change, record_platform_audit
from app.modules.identity.public import ProtectedContact
from app.modules.platform.application.registry import (
    ADMINISTRATOR_INVITED,
    AdministratorInvited,
)
from app.modules.platform.application.staff_access import StaffUnitOfWork
from app.modules.platform.domain.societies import (
    CHANGES,
    STATES,
    OrganisationType,
    SocietyStatus,
)
from app.modules.platform.domain.staff import CREATE_SOCIETY, MANAGE_SOCIETY, READ_SOCIETIES
from app.modules.platform.infrastructure.tables import SocietyRegistration
from app.shared.identifiers import new_id
from app.shared.pagination import Page, encode_cursor


class StatusChangeRefused(Conflict):
    code = "society.status_change_refused"
    title = "The society is not in a state that allows this"


class CreationKeyReused(Invalid):
    code = "idempotency.key_reused"
    title = "This idempotency key was already used for a different request"


@dataclass(frozen=True)
class NewSociety:
    name: str
    organisation_type: OrganisationType
    state_code: str


def register_society(
    uow: StaffUnitOfWork, clock: Clock, new: NewSociety, creation_key: str
) -> SocietyRegistration:
    uow.authorise(CREATE_SOCIETY)
    if new.state_code not in STATES:
        raise Invalid(
            fields=[FieldError("body.state_code", "state_unknown", "Not a state of India")]
        )
    uow.session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"society:{creation_key}"},
    )
    existing = uow.session.scalar(
        select(SocietyRegistration).where(SocietyRegistration.creation_key == creation_key)
    )
    if existing is not None:
        same = (existing.name, existing.organisation_type, existing.state_code) == (
            new.name,
            new.organisation_type,
            new.state_code,
        )
        if not same:
            raise CreationKeyReused
        return existing
    now = clock.now()
    society = SocietyRegistration(
        society_id=new_id(),
        name=new.name,
        organisation_type=new.organisation_type,
        state_code=new.state_code,
        status=SocietyStatus.ONBOARDING,
        creation_key=creation_key,
        version=1,
        created_at=now,
        updated_at=now,
    )
    uow.session.add(society)
    uow.session.flush()
    _audit(uow, clock, society, "platform.society.registered", {"name": Change(None, new.name)})
    return society


def invite_administrator(
    uow: StaffUnitOfWork, clock: Clock, society_id: uuid.UUID, name: str, contact: ProtectedContact
) -> SocietyRegistration:
    """Also corrects the person, or renews an invitation that has expired.

    The platform cannot write into a society. It leaves an event, and the society's own worker
    creates the invitation. The society ignores the event once it has an administrator, so the
    platform cannot give itself access to a running society.
    """
    uow.authorise(CREATE_SOCIETY)
    society = uow.session.get(SocietyRegistration, society_id, with_for_update=True)
    if society is None:
        raise NotFound
    if society.status == SocietyStatus.CLOSED:
        raise StatusChangeRefused
    society.administrator_name = name
    society.administrator_contact_kind = contact.kind
    society.administrator_contact_hash = contact.hash
    society.administrator_contact_encrypted = contact.encrypted
    society.updated_at = clock.now()
    society.version += 1
    _audit(uow, clock, society, "platform.society.administrator_invited", {})
    context = SocietyContext(society_id, SYSTEM, uow.request_id)
    inside = enter_society(uow.session, context, DenyAll())
    publish(inside, ADMINISTRATOR_INVITED, AdministratorInvited(), clock)
    return society


def list_societies(
    uow: StaffUnitOfWork, *, limit: int, cursor: str | None = None
) -> Page[SocietyRegistration]:
    """Newest first."""
    uow.authorise(READ_SOCIETIES)
    query = select(SocietyRegistration)
    if cursor is not None:
        query = query.where(SocietyRegistration.society_id < id_from_cursor(cursor))
    rows = uow.session.scalars(
        query.order_by(SocietyRegistration.society_id.desc()).limit(limit + 1)
    ).all()
    page = rows[:limit]
    return Page(page, encode_cursor(page[-1].society_id) if len(rows) > limit else None)


def read_society(uow: StaffUnitOfWork, society_id: uuid.UUID) -> SocietyRegistration:
    uow.authorise(READ_SOCIETIES)
    society = uow.session.get(SocietyRegistration, society_id)
    if society is None:
        raise NotFound
    return society


def change_status(
    uow: StaffUnitOfWork, clock: Clock, society_id: uuid.UUID, target: SocietyStatus, reason: str
) -> SocietyRegistration:
    uow.authorise(MANAGE_SOCIETY)
    society = uow.session.get(SocietyRegistration, society_id, with_for_update=True)
    if society is None:
        raise NotFound
    before = SocietyStatus(society.status)
    if before not in CHANGES[target]:
        raise StatusChangeRefused
    now = clock.now()
    society.status = target
    society.updated_at = now
    society.version += 1
    if society.activated_at is None:
        society.activated_at = now
    _audit(
        uow,
        clock,
        society,
        "platform.society.status_changed",
        {"status": Change(before, target)},
        reason,
    )
    return society


def _audit(
    uow: StaffUnitOfWork,
    clock: Clock,
    society: SocietyRegistration,
    action: str,
    changes: dict[str, Change],
    reason: str | None = None,
) -> None:
    record_platform_audit(
        uow.session,
        clock,
        staff_id=uow.staff_id,
        action=action,
        object_type="platform.society",
        object_id=society.society_id,
        changes=changes,
        reason=reason,
        request_id=uow.request_id,
    )
