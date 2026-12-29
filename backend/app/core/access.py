"""Ports that decide who may do what.

`core` needs the answers but may not import the modules that know them. `identity` implements the
`Authenticator` and `access` the `AccessPolicy`. `DenyAll` serves where nobody may act.
"""

import uuid
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy.orm import Session

from app.core.context import SocietyContext
from app.core.errors import DomainError, PermissionDenied


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    session_id: uuid.UUID


@dataclass(frozen=True)
class Scope:
    """One thing inside a society that a role can be limited to, for example one flat."""

    kind: str
    id: uuid.UUID


class Authenticator(Protocol):
    def authenticate(self, access_token: str) -> Principal | None:
        """Checks the token itself. It needs no database."""

    def is_session_active(self, session: Session, principal: Principal) -> bool:
        """Checks that the person has not signed out since. The user must already be entered."""


class AccessPolicy(Protocol):
    def has_active_membership(
        self, session: Session, user_id: uuid.UUID, society_id: uuid.UUID
    ) -> bool: ...

    def refusal(
        self, session: Session, context: SocietyContext, permission: str, target: Scope | None
    ) -> DomainError | None:
        """Why this is not allowed, or None. Without a target the whole society is meant."""


class DenyAll:
    def authenticate(self, access_token: str) -> Principal | None:
        return None

    def is_session_active(self, session: Session, principal: Principal) -> bool:
        return False

    def has_active_membership(
        self, session: Session, user_id: uuid.UUID, society_id: uuid.UUID
    ) -> bool:
        return False

    def refusal(
        self, session: Session, context: SocietyContext, permission: str, target: Scope | None
    ) -> DomainError | None:
        return PermissionDenied()
