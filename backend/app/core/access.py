"""Ports that decide who may do what.

`core` needs the answers but may not import the modules that know them. `identity` implements the
`Authenticator`. The `access` module will implement the `AccessPolicy`. Until then `DenyAll`
refuses everybody, so nothing inside a society can be reached by accident.
"""

import uuid
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy.orm import Session

from app.core.context import SocietyContext


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    session_id: uuid.UUID


class Authenticator(Protocol):
    def authenticate(self, access_token: str) -> Principal | None:
        """Checks the token itself. It needs no database."""

    def is_session_active(self, session: Session, principal: Principal) -> bool:
        """Checks that the person has not signed out since. The user must already be entered."""


class AccessPolicy(Protocol):
    def has_active_membership(
        self, session: Session, user_id: uuid.UUID, society_id: uuid.UUID
    ) -> bool: ...

    def is_allowed(self, session: Session, context: SocietyContext, permission: str) -> bool: ...


class DenyAll:
    def authenticate(self, access_token: str) -> Principal | None:
        return None

    def is_session_active(self, session: Session, principal: Principal) -> bool:
        return False

    def has_active_membership(
        self, session: Session, user_id: uuid.UUID, society_id: uuid.UUID
    ) -> bool:
        return False

    def is_allowed(self, session: Session, context: SocietyContext, permission: str) -> bool:
        return False
