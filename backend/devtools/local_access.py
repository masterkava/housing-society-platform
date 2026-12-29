"""Synthetic users and societies for local work.

Sign-in is real. The memberships are invented here until the access module exists.
This package is not copied into the container image, so it cannot reach staging or production.
"""

import uuid

from sqlalchemy.orm import Session

from app.core.context import SocietyContext
from app.modules.identity.application.services import IdentityServices
from app.modules.identity.application.sign_in import set_contact
from app.modules.identity.domain.contact import Contact, ContactKind
from app.modules.identity.infrastructure.tables import UserAccount

GREEN_PARK = uuid.UUID("01900000-0000-7000-8000-00000000000a")
LAKE_VIEW = uuid.UUID("01900000-0000-7000-8000-00000000000b")
ASHA = uuid.UUID("01900000-0000-7000-8000-000000000001")
BIMAL = uuid.UUID("01900000-0000-7000-8000-000000000002")

# Invented addresses in a domain that is reserved for examples.
USERS = {"asha@example.com": ASHA, "bimal@example.com": BIMAL}
MEMBERSHIPS = {(ASHA, GREEN_PARK), (ASHA, LAKE_VIEW), (BIMAL, LAKE_VIEW)}


class LocalAccess:
    def has_active_membership(
        self, session: Session, user_id: uuid.UUID, society_id: uuid.UUID
    ) -> bool:
        return (user_id, society_id) in MEMBERSHIPS

    def is_allowed(self, session: Session, context: SocietyContext, permission: str) -> bool:
        return True


def add_local_users(services: IdentityServices) -> None:
    now = services.clock.now()
    with services.database.transaction() as session:
        for email, user_id in USERS.items():
            if session.get(UserAccount, user_id) is None:
                account = UserAccount(id=user_id, status="active", created_at=now, updated_at=now)
                set_contact(services, account, Contact(ContactKind.EMAIL, email))
                session.add(account)
