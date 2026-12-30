"""The decision whether a set of roles allows something. No database, no clock."""

import uuid
from collections.abc import Collection, Iterable
from dataclasses import dataclass

from app.core.access import Scope
from app.modules.access.domain.catalogue import (
    MEMBER_PERMISSIONS,
    ROLE_PERMISSIONS,
    RoleKey,
)


@dataclass(frozen=True)
class HeldRole:
    """A role that somebody holds now, wherever it comes from.

    No scope means the whole society. `limited_to` narrows the role to some of its permissions,
    for example the powers stated for a representative, or what an owner lets a tenant do.
    """

    role: RoleKey
    scope: Scope | None = None
    limited_to: frozenset[str] | None = None
    acting_for: uuid.UUID | None = None

    @property
    def permissions(self) -> frozenset[str]:
        granted = ROLE_PERMISSIONS[self.role]
        return granted if self.limited_to is None else granted & self.limited_to


def allows(
    roles: Iterable[HeldRole],
    permission: str,
    target: Scope | None,
    around: Collection[Scope] = (),
) -> bool:
    """A role for one flat never answers a question about the whole society.

    `around` holds the buildings that the target stands in. A role for one of them covers it.
    """
    if permission in MEMBER_PERMISSIONS and target is None:
        return True
    return any(
        permission in held.permissions
        and (held.scope is None or held.scope == target or held.scope in around)
        for held in roles
    )


def society_permissions(roles: Iterable[HeldRole]) -> frozenset[str]:
    granted = [held.permissions for held in roles if held.scope is None]
    return MEMBER_PERMISSIONS.union(*granted)


def building_permissions(roles: Iterable[HeldRole]) -> frozenset[str]:
    """What somebody may do in one or some buildings only."""
    granted = [held.permissions for held in roles if held.scope and held.scope.kind == "node"]
    return frozenset().union(*granted)
