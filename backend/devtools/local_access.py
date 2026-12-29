"""Synthetic users and societies for local work, until F1 brings real sign-in.

This package is not copied into the container image, so it cannot reach staging or production.
"""

import uuid

from sqlalchemy.orm import Session

from app.core.access import Principal
from app.core.context import SocietyContext

GREEN_PARK = uuid.UUID("01900000-0000-7000-8000-00000000000a")
LAKE_VIEW = uuid.UUID("01900000-0000-7000-8000-00000000000b")
ASHA = uuid.UUID("01900000-0000-7000-8000-000000000001")
BIMAL = uuid.UUID("01900000-0000-7000-8000-000000000002")

USERS = {"asha": ASHA, "bimal": BIMAL}
MEMBERSHIPS = {(ASHA, GREEN_PARK), (ASHA, LAKE_VIEW), (BIMAL, LAKE_VIEW)}


class LocalAccess:
    def authenticate(self, access_token: str) -> Principal | None:
        user_id = USERS.get(access_token)
        return Principal(user_id) if user_id else None

    def has_active_membership(
        self, session: Session, user_id: uuid.UUID, society_id: uuid.UUID
    ) -> bool:
        return (user_id, society_id) in MEMBERSHIPS

    def is_allowed(self, session: Session, context: SocietyContext, permission: str) -> bool:
        return True
