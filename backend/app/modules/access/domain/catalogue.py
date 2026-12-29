"""Every permission, every standard role, and who may appoint whom (RBAC_SECURITY.md section 4).

Standard roles live in code and not in each society's rows (ADR-032). A permission that a new
module brings therefore works in every society at once.
"""

import enum
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Permission:
    # MULTI_TENANCY.md section 9. Reading always works.
    when_suspended: bool = False


ALWAYS = Permission(when_suspended=True)

PERMISSIONS: Mapping[str, Permission] = {
    "access.capability.read": ALWAYS,
    "access.membership.read": ALWAYS,
    "access.membership.cancel": ALWAYS,
    "access.invitation.read": ALWAYS,
    "access.invitation.create": Permission(),
    "access.invitation.cancel": ALWAYS,
    "access.assignment.read": ALWAYS,
    # The use case allows only the replacement of an administrator during a suspension.
    "access.assignment.create": ALWAYS,
    "access.assignment.approve": ALWAYS,
    "access.assignment.cancel": ALWAYS,
    "audit.record.read": ALWAYS,
    "society.profile.read": ALWAYS,
    "society.profile.update": Permission(),
    "society.structure.read": ALWAYS,
    "society.structure.manage": Permission(),
    "system.check.create": ALWAYS,
    "system.job.read": ALWAYS,
}

# What every member of a society may do, whatever their role.
MEMBER_PERMISSIONS = frozenset({"access.capability.read"})


class RoleKey(enum.StrEnum):
    SOCIETY_ADMIN = "society_admin"
    CHAIRMAN = "chairman"
    SECRETARY = "secretary"
    TREASURER = "treasurer"
    COMMITTEE_MEMBER = "committee_member"
    ACCOUNTANT = "accountant"
    FACILITY_MANAGER = "facility_manager"
    SOCIETY_STAFF = "society_staff"
    SECURITY_GUARD = "security_guard"
    OWNER = "owner"
    TENANT = "tenant"
    FAMILY_MEMBER = "family_member"


_READ_ACCESS = frozenset(
    {"access.membership.read", "access.invitation.read", "access.assignment.read"}
)

_READ_SOCIETY = frozenset({"society.profile.read", "society.structure.read"})

ROLE_PERMISSIONS: Mapping[RoleKey, frozenset[str]] = {
    RoleKey.SOCIETY_ADMIN: _READ_ACCESS
    | _READ_SOCIETY
    | {
        "society.profile.update",
        "society.structure.manage",
        "access.membership.cancel",
        "access.invitation.create",
        "access.invitation.cancel",
        "access.assignment.create",
        "access.assignment.cancel",
        "audit.record.read",
        "system.check.create",
        "system.job.read",
    },
    RoleKey.CHAIRMAN: _READ_ACCESS
    | _READ_SOCIETY
    | {"access.assignment.approve", "audit.record.read"},
    RoleKey.SECRETARY: _READ_ACCESS
    | _READ_SOCIETY
    | {"access.assignment.create", "access.assignment.approve", "audit.record.read"},
    RoleKey.TREASURER: _READ_ACCESS | _READ_SOCIETY | {"access.assignment.approve"},
    RoleKey.COMMITTEE_MEMBER: _READ_SOCIETY,
    RoleKey.ACCOUNTANT: _READ_SOCIETY,
    RoleKey.FACILITY_MANAGER: _READ_SOCIETY
    | {"access.membership.read", "access.assignment.read", "access.assignment.create"},
    RoleKey.SOCIETY_STAFF: frozenset(),
    RoleKey.SECURITY_GUARD: frozenset(),
    # These three come from the property register, never from an appointment.
    RoleKey.OWNER: frozenset(),
    RoleKey.TENANT: frozenset(),
    RoleKey.FAMILY_MEMBER: frozenset(),
}

OFFICES = frozenset(
    {RoleKey.CHAIRMAN, RoleKey.SECRETARY, RoleKey.TREASURER, RoleKey.COMMITTEE_MEMBER}
)
# Work that can be limited to one building.
FOR_ONE_BUILDING = frozenset(
    {RoleKey.FACILITY_MANAGER, RoleKey.SOCIETY_STAFF, RoleKey.SECURITY_GUARD}
)
# Offices that one person holds at a time.
SINGLE_SEAT = OFFICES - {RoleKey.COMMITTEE_MEMBER}


@dataclass(frozen=True)
class GrantRule:
    """Who may propose somebody for a role, and who must agree. No approvers: nobody must."""

    proposers: frozenset[RoleKey]
    approvers: frozenset[RoleKey] = frozenset()


_ADMIN = frozenset({RoleKey.SOCIETY_ADMIN})
_OFFICE_PROPOSERS = frozenset({RoleKey.SOCIETY_ADMIN, RoleKey.SECRETARY})
_CHAIRMAN = frozenset({RoleKey.CHAIRMAN})

GRANT_RULES: Mapping[RoleKey, GrantRule] = {
    RoleKey.SECURITY_GUARD: GrantRule(_ADMIN | {RoleKey.FACILITY_MANAGER}),
    RoleKey.SOCIETY_STAFF: GrantRule(_ADMIN | {RoleKey.FACILITY_MANAGER}),
    RoleKey.FACILITY_MANAGER: GrantRule(_ADMIN, frozenset({RoleKey.SECRETARY})),
    RoleKey.ACCOUNTANT: GrantRule(_ADMIN, frozenset({RoleKey.TREASURER})),
    RoleKey.SOCIETY_ADMIN: GrantRule(_ADMIN, _CHAIRMAN | {RoleKey.SECRETARY}),
    # The other office holders agree to a new chairman, so that a vacant chair can be filled.
    RoleKey.CHAIRMAN: GrantRule(_OFFICE_PROPOSERS, SINGLE_SEAT),
    RoleKey.SECRETARY: GrantRule(_OFFICE_PROPOSERS, _CHAIRMAN),
    RoleKey.TREASURER: GrantRule(_OFFICE_PROPOSERS, _CHAIRMAN),
    RoleKey.COMMITTEE_MEMBER: GrantRule(_OFFICE_PROPOSERS, _CHAIRMAN),
}
