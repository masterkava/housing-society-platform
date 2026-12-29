"""Synthetic people and societies for local work.

Sign-in and access are real. Only the way these rows get here is short: nobody had to be invited.
This package is not copied into the container image, so it cannot reach staging or production.
"""

import uuid

from pydantic import SecretStr
from sqlalchemy import select

from app.core.access import DenyAll
from app.core.clock import SystemClock
from app.core.config import ApiSettings
from app.core.context import SYSTEM, SocietyContext
from app.core.database import Database
from app.entrypoints.api import build_identity
from app.modules.access.infrastructure.tables import RoleAssignment, SocietyMembership
from app.modules.access.public import RoleKey
from app.modules.identity.application.sign_in import set_contact
from app.modules.identity.domain.contact import Contact, ContactKind
from app.modules.identity.infrastructure.tables import UserAccount
from app.modules.platform.application.staff import add_staff
from app.modules.platform.application.staff_access import find_staff
from app.modules.platform.infrastructure.tables import SocietyRegistration
from devtools.local_staff_issuer import STAFF

GREEN_PARK = uuid.UUID("01900000-0000-7000-8000-00000000000a")
LAKE_VIEW = uuid.UUID("01900000-0000-7000-8000-00000000000b")
ASHA = uuid.UUID("01900000-0000-7000-8000-000000000001")
BIMAL = uuid.UUID("01900000-0000-7000-8000-000000000002")
CHITRA = uuid.UUID("01900000-0000-7000-8000-000000000003")

SOCIETIES = {GREEN_PARK: "Green Park", LAKE_VIEW: "Lake View"}
# Invented addresses in a domain that is reserved for examples.
PEOPLE = {
    ASHA: ("Asha", "asha@example.com"),
    BIMAL: ("Bimal", "bimal@example.com"),
    CHITRA: ("Chitra", "chitra@example.com"),
}
ROLES = {
    GREEN_PARK: {ASHA: RoleKey.SOCIETY_ADMIN, CHITRA: RoleKey.TREASURER},
    LAKE_VIEW: {
        ASHA: RoleKey.SOCIETY_ADMIN,
        BIMAL: RoleKey.SECRETARY,
        CHITRA: RoleKey.COMMITTEE_MEMBER,
    },
}


def seed(settings: ApiSettings, platform_database_url: str) -> None:
    """May be run again. It adds what is missing."""
    now = SystemClock().now()
    platform, society_side, identity_side = (
        Database(url.get_secret_value(), process="seed", pool_size=1)
        for url in (
            SecretStr(platform_database_url),
            settings.database_url,
            settings.identity_database_url,
        )
    )
    identity = build_identity(settings, identity_side, SystemClock(), {}, _NoBreaches())
    with identity_side.transaction() as session:
        for user_id, (_, email) in PEOPLE.items():
            if session.get(UserAccount, user_id) is None:
                account = UserAccount(id=user_id, status="active", created_at=now, updated_at=now)
                set_contact(identity.services, account, Contact(ContactKind.EMAIL, email))
                session.add(account)
    with platform.transaction() as session:
        for subject, display_name, role in STAFF:
            if find_staff(session, subject) is None:
                add_staff(
                    session, SystemClock(), subject=subject, display_name=display_name, role=role
                )
        for society_id, name in SOCIETIES.items():
            if session.get(SocietyRegistration, society_id) is None:
                session.add(
                    SocietyRegistration(
                        society_id=society_id,
                        name=name,
                        organisation_type="cooperative_housing_society",
                        state_code="MH",
                        status="active",
                        creation_key=f"local-{name}",
                        version=1,
                        created_at=now,
                        updated_at=now,
                        activated_at=now,
                    )
                )
    for society_id, roles in ROLES.items():
        context = SocietyContext(society_id, SYSTEM, "local-seed")
        with society_side.society_transaction(context, DenyAll()) as uow:
            present = set(
                uow.session.scalars(
                    select(SocietyMembership.user_account_id).where(
                        SocietyMembership.society_id == society_id
                    )
                )
            )
            for user_id, role in roles.items():
                if user_id in present:
                    continue
                membership = SocietyMembership(
                    id=uuid.uuid7(),
                    society_id=society_id,
                    user_account_id=user_id,
                    display_name=PEOPLE[user_id][0],
                    started_at=now,
                )
                uow.session.add(membership)
                uow.session.flush()
                uow.session.add(
                    RoleAssignment(
                        id=uuid.uuid7(),
                        society_id=society_id,
                        membership_id=membership.id,
                        role=role,
                        status="active",
                        reason="local seed",
                        proposed_at=now,
                    )
                )
    for database in (platform, society_side, identity_side):
        database.close()


class _NoBreaches:
    def contains(self, password: str) -> bool:
        return False
