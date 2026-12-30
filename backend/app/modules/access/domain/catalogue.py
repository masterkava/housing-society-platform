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
    "accounting.chart.manage": Permission(),
    "accounting.journal.adjust": Permission(),
    "accounting.journal.create": Permission(),
    # A society can take its books with it at any time.
    "accounting.journal.export": ALWAYS,
    "accounting.journal.post": Permission(),
    "accounting.journal.read": ALWAYS,
    "accounting.journal.reverse": Permission(),
    "accounting.period.close": Permission(),
    "accounting.period.confirm": Permission(),
    "accounting.period.prepare": Permission(),
    "accounting.period.read": ALWAYS,
    # The one kind of notice that also goes out during a suspension.
    "announcements.emergency.send": ALWAYS,
    "announcements.notice.manage": Permission(),
    "announcements.notice.publish": Permission(),
    "announcements.notice.read": ALWAYS,
    "announcements.notice.withdraw": ALWAYS,
    "announcements.own.read": ALWAYS,
    "assets.contract.manage": Permission(),
    "assets.contract.read": ALWAYS,
    "audit.record.read": ALWAYS,
    "committee.directory.read": ALWAYS,
    "billing.account.read": ALWAYS,
    "billing.adjustment.approve": Permission(),
    "billing.adjustment.prepare": Permission(),
    "billing.adjustment.second": Permission(),
    "billing.charge.manage": Permission(),
    "billing.opening.approve": Permission(),
    "billing.opening.prepare": Permission(),
    "billing.own.read": ALWAYS,
    "billing.run.approve": Permission(),
    "billing.run.prepare": Permission(),
    "committee.holding.approve": Permission(),
    "committee.holding.cancel": ALWAYS,
    "committee.holding.confirm": Permission(),
    "committee.holding.create": Permission(),
    "committee.holding.read": ALWAYS,
    "committee.term.manage": Permission(),
    "expenses.bank.approve": Permission(),
    "expenses.budget.approve": Permission(),
    "expenses.budget.prepare": Permission(),
    "expenses.invoice.approve": Permission(),
    "expenses.invoice.prepare": Permission(),
    "expenses.invoice.read": ALWAYS,
    "expenses.invoice.second": Permission(),
    "expenses.payment.approve": Permission(),
    "expenses.payment.prepare": Permission(),
    "expenses.payment.read": ALWAYS,
    "expenses.payment.second": Permission(),
    "expenses.policy.approve": Permission(),
    "expenses.policy.propose": Permission(),
    "expenses.vendor.manage": Permission(),
    # Raising and working on complaints goes on during a suspension.
    "complaints.complaint.manage": ALWAYS,
    "complaints.complaint.read": ALWAYS,
    "complaints.complaint.work": ALWAYS,
    "complaints.home.create": ALWAYS,
    "complaints.own.read": ALWAYS,
    "complaints.own.update": ALWAYS,
    "complaints.rule.manage": Permission(),
    "documents.document.manage": Permission(),
    "documents.document.read": ALWAYS,
    "documents.file.upload": Permission(),
    "documents.flat.read": ALWAYS,
    "documents.own.read": ALWAYS,
    "notifications.inbox.read": ALWAYS,
    "notifications.inbox.update": ALWAYS,
    "payments.cancellation.approve": Permission(),
    "payments.deposit.confirm": ALWAYS,
    "payments.own.read": ALWAYS,
    "payments.receipt.read": ALWAYS,
    "payments.reconciliation.complete": Permission(),
    "payments.reconciliation.prepare": Permission(),
    "payments.statement.import": Permission(),
    "payments.statement.read": ALWAYS,
    "payments.receipt.record": ALWAYS,
    "people.contact.read": ALWAYS,
    "people.document.record": Permission(),
    "people.name.read": ALWAYS,
    "people.own.update": ALWAYS,
    "people.party.read": ALWAYS,
    "people.party.update": Permission(),
    "people.representation.approve": Permission(),
    "people.representation.create": Permission(),
    "people.representation.read": ALWAYS,
    "privacy.consent.read": ALWAYS,
    "privacy.deletion.approve": Permission(),
    "privacy.deletion.propose": Permission(),
    "privacy.deletion.read": ALWAYS,
    # Keeping data is always possible.
    "privacy.deletion.stop": ALWAYS,
    "privacy.own.read": ALWAYS,
    "privacy.own.update": ALWAYS,
    "property.delegation.manage": ALWAYS,
    "property.home.read": ALWAYS,
    "property.household.manage": ALWAYS,
    "property.member.manage": Permission(),
    "property.member.read": ALWAYS,
    # Moving out must stay possible.
    "property.occupancy.manage": ALWAYS,
    "property.parking.manage": Permission(),
    "property.register.approve": Permission(),
    "property.register.import": Permission(),
    "property.register.read": ALWAYS,
    "property.register.update": Permission(),
    "property.vehicle.manage": ALWAYS,
    "residency.application.approve": Permission(),
    "residency.application.confirm": Permission(),
    "residency.application.create": Permission(),
    "residency.application.process": Permission(),
    "residency.application.read": ALWAYS,
    "residency.own.read": ALWAYS,
    "society.profile.read": ALWAYS,
    "society.profile.update": Permission(),
    "society.structure.read": ALWAYS,
    "society.structure.manage": Permission(),
    "system.check.create": ALWAYS,
    "system.job.read": ALWAYS,
    # A dispute with the platform must not make a gate unsafe.
    "visitors.entry.read": ALWAYS,
    "visitors.entry.record": ALWAYS,
    "visitors.gate.manage": ALWAYS,
    "visitors.helper.manage": ALWAYS,
    "visitors.household.manage": ALWAYS,
    "visitors.incident.close": ALWAYS,
    "visitors.incident.read": ALWAYS,
    "visitors.incident.report": ALWAYS,
    "visitors.own.read": ALWAYS,
}

# What every member of a society may do, whatever their role.
MEMBER_PERMISSIONS = frozenset(
    {
        "access.capability.read",
        "announcements.own.read",
        "billing.own.read",
        "committee.directory.read",
        # Those they raised, those of their home, and those given to them.
        "complaints.own.read",
        "complaints.own.update",
        # A file stays with whoever uploaded it, until something that they may write uses it.
        "documents.file.upload",
        "documents.own.read",
        "notifications.inbox.read",
        "notifications.inbox.update",
        "payments.own.read",
        "people.own.update",
        "privacy.own.read",
        "privacy.own.update",
        "property.home.read",
        "residency.own.read",
        "visitors.own.read",
    }
)


class RoleKey(enum.StrEnum):
    SOCIETY_ADMIN = "society_admin"
    CHAIRMAN = "chairman"
    SECRETARY = "secretary"
    TREASURER = "treasurer"
    COMMITTEE_MEMBER = "committee_member"
    ACCOUNTANT = "accountant"
    AUDITOR = "auditor"
    FACILITY_MANAGER = "facility_manager"
    SOCIETY_STAFF = "society_staff"
    SECURITY_GUARD = "security_guard"
    OWNER = "owner"
    TENANT = "tenant"
    FAMILY_MEMBER = "family_member"


_READ_ACCESS = frozenset(
    {"access.membership.read", "access.invitation.read", "access.assignment.read"}
)

_READ_SOCIETY = frozenset({"society.profile.read", "society.structure.read", "people.name.read"})
# What the whole committee and the administrator see.
_READ_REGISTERS = _READ_SOCIETY | {
    "announcements.notice.read",
    "assets.contract.read",
    "committee.holding.read",
    "complaints.complaint.read",
    "documents.document.read",
    "people.party.read",
    "property.member.read",
    "property.register.read",
    "residency.application.read",
}
# Permissions about a household. Residents have them for their own, see `property.RegisterRoles`.
_HOUSEHOLD = frozenset({"property.household.manage", "property.vehicle.manage"})
# The office may look a visitor up, but never answers for a household.
_AT_HOME = _HOUSEHOLD | {"complaints.home.create", "visitors.household.manage"}
_WATCH_GATE = frozenset(
    {
        "visitors.entry.read",
        "visitors.gate.manage",
        "visitors.helper.manage",
        "visitors.incident.read",
    }
)
_WATCH_PRIVACY = frozenset(
    {"privacy.consent.read", "privacy.deletion.read", "privacy.deletion.stop"}
)
# `work` says who can be given a complaint.
_HANDLE_COMPLAINTS = frozenset({"complaints.complaint.manage", "complaints.complaint.work"})
_KEEP_REGISTERS = _HOUSEHOLD | {
    "documents.document.manage",
    # Sale deeds and agreements name people, so the rest of the committee does not see them.
    "documents.flat.read",
    "people.party.update",
    "people.contact.read",
    "property.occupancy.manage",
    "property.parking.manage",
    "property.register.update",
    "residency.application.confirm",
    "residency.application.create",
    "residency.application.process",
}

_WRITE_NOTICES = frozenset({"announcements.notice.manage", "announcements.emergency.send"})
_PUBLISH_NOTICES = frozenset({"announcements.notice.publish", "announcements.notice.withdraw"})

_READ_BOOKS = frozenset(
    {
        "accounting.journal.read",
        "accounting.period.read",
        "assets.contract.read",
        "billing.account.read",
        "expenses.invoice.read",
        "expenses.payment.read",
        "payments.receipt.read",
        "payments.statement.read",
    }
)

ROLE_PERMISSIONS: Mapping[RoleKey, frozenset[str]] = {
    RoleKey.SOCIETY_ADMIN: _READ_ACCESS
    | _READ_REGISTERS
    | _KEEP_REGISTERS
    | _WRITE_NOTICES
    | _WATCH_GATE
    | _HANDLE_COMPLAINTS
    | _WATCH_PRIVACY
    | {
        "privacy.deletion.propose",
        "announcements.notice.withdraw",
        "assets.contract.manage",
        "committee.holding.cancel",
        "complaints.rule.manage",
        "committee.holding.create",
        "committee.term.manage",
        "people.representation.create",
        "property.register.import",
        "people.representation.read",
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
    | _READ_REGISTERS
    | _READ_BOOKS
    | _WRITE_NOTICES
    | _PUBLISH_NOTICES
    | _WATCH_PRIVACY
    | {
        # The administrator or the secretary proposes. What is deleted never comes back.
        "privacy.deletion.approve",
        "access.assignment.approve",
        "accounting.period.confirm",
        "audit.record.read",
        "billing.adjustment.second",
        "committee.holding.approve",
        "committee.holding.confirm",
        "expenses.invoice.second",
        "expenses.payment.second",
        "expenses.policy.approve",
        "people.representation.read",
        # Also because the secretary cannot decide about their own flat.
        "residency.application.approve",
        "visitors.incident.read",
    },
    RoleKey.SECRETARY: _READ_ACCESS
    | _READ_REGISTERS
    | _KEEP_REGISTERS
    | _WRITE_NOTICES
    | _PUBLISH_NOTICES
    | _WATCH_GATE
    | _HANDLE_COMPLAINTS
    | _WATCH_PRIVACY
    | {
        "assets.contract.manage",
        "privacy.deletion.propose",
        "complaints.rule.manage",
        "access.assignment.approve",
        # To agree to the reopening of a month. The books themselves stay closed to them.
        "accounting.period.confirm",
        "accounting.period.read",
        "billing.account.read",
        "expenses.invoice.read",
        "expenses.payment.read",
        "payments.receipt.read",
        # To agree to a write-off after the treasurer.
        "billing.adjustment.second",
        "audit.record.read",
        "committee.holding.approve",
        "committee.holding.create",
        "committee.term.manage",
        "people.document.record",
        "people.representation.approve",
        "property.member.manage",
        "property.register.approve",
        "residency.application.approve",
        "people.representation.read",
        "visitors.incident.close",
    },
    RoleKey.TREASURER: _READ_ACCESS
    | _READ_REGISTERS
    | _READ_BOOKS
    | {
        "access.assignment.approve",
        "accounting.journal.adjust",
        "accounting.journal.export",
        "accounting.journal.post",
        "accounting.period.close",
        "billing.adjustment.approve",
        "billing.opening.approve",
        "billing.run.approve",
        "committee.holding.approve",
        "expenses.bank.approve",
        "expenses.budget.approve",
        "expenses.invoice.approve",
        "expenses.payment.approve",
        "payments.cancellation.approve",
        "payments.reconciliation.complete",
        "payments.deposit.confirm",
    },
    RoleKey.COMMITTEE_MEMBER: _READ_REGISTERS | {"visitors.incident.read"},
    # Prepares everything and approves nothing.
    RoleKey.ACCOUNTANT: _READ_SOCIETY
    | _READ_BOOKS
    | {
        "accounting.chart.manage",
        "accounting.journal.create",
        "accounting.journal.export",
        "accounting.journal.reverse",
        "accounting.period.prepare",
        "billing.adjustment.prepare",
        "billing.charge.manage",
        "billing.opening.prepare",
        "billing.run.prepare",
        "expenses.budget.prepare",
        "expenses.invoice.prepare",
        "expenses.payment.prepare",
        "expenses.policy.propose",
        "expenses.vendor.manage",
        "payments.deposit.confirm",
        "payments.receipt.record",
        "payments.reconciliation.prepare",
        "payments.statement.import",
        "property.register.read",
    },
    # Reads and changes nothing. The registers of members are part of what an audit looks at.
    RoleKey.AUDITOR: _READ_SOCIETY
    | _READ_BOOKS
    | {"accounting.journal.export", "property.member.read"},
    RoleKey.FACILITY_MANAGER: _READ_SOCIETY
    | _WRITE_NOTICES
    | _WATCH_GATE
    | _HANDLE_COMPLAINTS
    | {
        "access.membership.read",
        "access.assignment.read",
        "access.assignment.create",
        # Enters the bills of the work that they order.
        "expenses.invoice.prepare",
        "expenses.invoice.read",
        "announcements.notice.read",
        "assets.contract.manage",
        "assets.contract.read",
        "complaints.complaint.read",
        "visitors.incident.close",
    },
    RoleKey.SOCIETY_STAFF: frozenset({"complaints.complaint.work"}),
    # Nothing else. The gate has answers of its own, without numbers or registers.
    RoleKey.SECURITY_GUARD: frozenset({"visitors.entry.record", "visitors.incident.report"}),
    # These three come from the property register, never from an appointment.
    RoleKey.OWNER: _AT_HOME
    | {
        "documents.flat.read",
        "property.delegation.manage",
        "residency.application.confirm",
        "residency.application.create",
        "residency.application.read",
    },
    RoleKey.TENANT: _AT_HOME | {"documents.flat.read", "property.delegation.manage"},
    RoleKey.FAMILY_MEMBER: _AT_HOME,
}

# These come from the committee register, never from an appointment.
OFFICES = frozenset(
    {RoleKey.CHAIRMAN, RoleKey.SECRETARY, RoleKey.TREASURER, RoleKey.COMMITTEE_MEMBER}
)
# Work that can be limited to one building. A gate serves the whole society, and so does its guard.
FOR_ONE_BUILDING = frozenset({RoleKey.FACILITY_MANAGER, RoleKey.SOCIETY_STAFF})


@dataclass(frozen=True)
class GrantRule:
    """Who may propose somebody for a role, and who must agree. No approvers: nobody must."""

    proposers: frozenset[RoleKey]
    approvers: frozenset[RoleKey] = frozenset()


_ADMIN = frozenset({RoleKey.SOCIETY_ADMIN})

GRANT_RULES: Mapping[RoleKey, GrantRule] = {
    RoleKey.SECURITY_GUARD: GrantRule(_ADMIN | {RoleKey.FACILITY_MANAGER}),
    RoleKey.SOCIETY_STAFF: GrantRule(_ADMIN | {RoleKey.FACILITY_MANAGER}),
    RoleKey.FACILITY_MANAGER: GrantRule(_ADMIN, frozenset({RoleKey.SECRETARY})),
    RoleKey.ACCOUNTANT: GrantRule(_ADMIN, frozenset({RoleKey.TREASURER})),
    # Not the treasurer, whose work the auditor looks at.
    RoleKey.AUDITOR: GrantRule(_ADMIN, frozenset({RoleKey.CHAIRMAN, RoleKey.SECRETARY})),
    RoleKey.SOCIETY_ADMIN: GrantRule(_ADMIN, frozenset({RoleKey.CHAIRMAN, RoleKey.SECRETARY})),
}


def roles_with(permission: str) -> frozenset[RoleKey]:
    return frozenset(role for role, granted in ROLE_PERMISSIONS.items() if permission in granted)
