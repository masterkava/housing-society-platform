"""Ports that decide who may do what.

`core` needs the answers but may not import the modules that know them. The `identity` and
`access` modules implement these in F1. Until then `DenyAll` refuses everybody, so nothing in
this phase can be reached by accident.
"""

import uuid
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy.orm import Session

from app.core.context import SocietyContext


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID


class Authenticator(Protocol):
    def authenticate(self, access_token: str) -> Principal | None: ...


class AccessPolicy(Protocol):
    def has_active_membership(
        self, session: Session, user_id: uuid.UUID, society_id: uuid.UUID
    ) -> bool: ...

    def is_allowed(self, session: Session, context: SocietyContext, permission: str) -> bool: ...


class DenyAll:
    def authenticate(self, access_token: str) -> Principal | None:
        return None

    def has_active_membership(
        self, session: Session, user_id: uuid.UUID, society_id: uuid.UUID
    ) -> bool:
        return False

    def is_allowed(self, session: Session, context: SocietyContext, permission: str) -> bool:
        return False
