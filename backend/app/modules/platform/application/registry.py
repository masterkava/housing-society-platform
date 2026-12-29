"""What the society side may read from the registry. Row-level security limits it to the current
society, and to societies the signed-in person belongs or is invited to."""

import uuid
from collections.abc import Collection
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.events import EventPayload, SocietyEvent
from app.modules.identity.public import ContactKind, ProtectedContact
from app.modules.platform.domain.societies import OrganisationType, SocietyStatus
from app.modules.platform.infrastructure.tables import SocietyRegistration


class AdministratorInvited(EventPayload):
    """The person's name and contact are read from the registry, not carried in the event."""


ADMINISTRATOR_INVITED = SocietyEvent("platform.administrator_invited.v1", AdministratorInvited)


@dataclass(frozen=True)
class RegistryEntry:
    name: str
    status: SocietyStatus


@dataclass(frozen=True)
class Registration:
    name: str
    organisation_type: OrganisationType
    state_code: str


@dataclass(frozen=True)
class FirstAdministrator:
    display_name: str = field(repr=False)
    contact: ProtectedContact


def read_status(session: Session, society_id: uuid.UUID) -> SocietyStatus | None:
    status = session.scalar(
        select(SocietyRegistration.status).where(SocietyRegistration.society_id == society_id)
    )
    return None if status is None else SocietyStatus(status)


def read_registration(session: Session, society_id: uuid.UUID) -> Registration:
    row = session.execute(
        select(
            SocietyRegistration.name,
            SocietyRegistration.organisation_type,
            SocietyRegistration.state_code,
        ).where(SocietyRegistration.society_id == society_id)
    ).one()
    return Registration(row.name, OrganisationType(row.organisation_type), row.state_code)


def read_names(
    session: Session, society_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, RegistryEntry]:
    rows = session.execute(
        select(
            SocietyRegistration.society_id, SocietyRegistration.name, SocietyRegistration.status
        ).where(SocietyRegistration.society_id.in_(society_ids))
    )
    return {row.society_id: RegistryEntry(row.name, SocietyStatus(row.status)) for row in rows}


def first_administrator(session: Session, society_id: uuid.UUID) -> FirstAdministrator | None:
    row = session.execute(
        select(
            SocietyRegistration.administrator_name,
            SocietyRegistration.administrator_contact_kind,
            SocietyRegistration.administrator_contact_hash,
            SocietyRegistration.administrator_contact_encrypted,
        ).where(SocietyRegistration.society_id == society_id)
    ).one_or_none()
    if row is None or row.administrator_name is None:
        return None
    return FirstAdministrator(
        row.administrator_name,
        ProtectedContact(
            ContactKind(row.administrator_contact_kind),
            row.administrator_contact_hash,
            row.administrator_contact_encrypted,
        ),
    )
