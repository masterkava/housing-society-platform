"""Memberships, invitations and roles, through the API with real sign-in and real access."""

import uuid
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from app.core.access import Scope
from app.core.context import SYSTEM, SocietyContext
from app.core.errors import PermissionDenied
from app.modules.access.application.policy import AccessControl
from app.modules.access.domain.catalogue import (
    GRANT_RULES,
    MEMBER_PERMISSIONS,
    PERMISSIONS,
    ROLE_PERMISSIONS,
    RoleKey,
)
from app.modules.access.domain.decision import HeldRole, allows, society_permissions
from tests.conftest import add_member, context_for
from tests.town import ASHA, BIMAL, CHITRA, DEVAN, WHY, Resident, Town, ok, refused

# The rules as data


COMMITTEE = "chairman secretary treasurer committee_member"

# What each role may do. A change here is a change of the security design (RBAC_SECURITY.md).
MATRIX = {
    "announcements.emergency.send": "society_admin chairman secretary facility_manager",
    "announcements.notice.manage": "society_admin chairman secretary facility_manager",
    "announcements.notice.publish": "chairman secretary",
    "announcements.notice.read": f"society_admin {COMMITTEE} facility_manager",
    "announcements.notice.withdraw": "society_admin chairman secretary",
    "access.membership.read": "society_admin chairman secretary treasurer facility_manager",
    "access.membership.cancel": "society_admin",
    "access.invitation.read": "society_admin chairman secretary treasurer",
    "access.invitation.create": "society_admin",
    "access.invitation.cancel": "society_admin",
    "access.assignment.read": "society_admin chairman secretary treasurer facility_manager",
    "access.assignment.create": "society_admin facility_manager",
    "access.assignment.approve": "chairman secretary treasurer",
    "access.assignment.cancel": "society_admin",
    "accounting.chart.manage": "accountant",
    "accounting.journal.adjust": "treasurer",
    "accounting.journal.create": "accountant",
    "accounting.journal.export": "treasurer accountant auditor",
    "accounting.journal.post": "treasurer",
    "accounting.journal.read": "chairman treasurer accountant auditor",
    "accounting.journal.reverse": "accountant",
    "accounting.period.close": "treasurer",
    "accounting.period.confirm": "chairman secretary",
    "accounting.period.prepare": "accountant",
    "accounting.period.read": "chairman secretary treasurer accountant auditor",
    "audit.record.read": "society_admin chairman secretary",
    "billing.account.read": "chairman secretary treasurer accountant auditor",
    "billing.adjustment.approve": "treasurer",
    "billing.adjustment.prepare": "accountant",
    "assets.contract.manage": "society_admin secretary facility_manager",
    "assets.contract.read": f"society_admin {COMMITTEE} accountant auditor facility_manager",
    "billing.adjustment.second": "chairman secretary",
    "billing.charge.manage": "accountant",
    "billing.opening.approve": "treasurer",
    "billing.opening.prepare": "accountant",
    "billing.run.approve": "treasurer",
    "billing.run.prepare": "accountant",
    "expenses.bank.approve": "treasurer",
    "expenses.budget.approve": "treasurer",
    "expenses.budget.prepare": "accountant",
    "expenses.invoice.approve": "treasurer",
    "expenses.invoice.prepare": "accountant facility_manager",
    "expenses.invoice.read": "chairman secretary treasurer accountant auditor facility_manager",
    "expenses.invoice.second": "chairman",
    "expenses.payment.approve": "treasurer",
    "expenses.payment.prepare": "accountant",
    "expenses.payment.read": "chairman secretary treasurer accountant auditor",
    "expenses.payment.second": "chairman",
    "expenses.policy.approve": "chairman",
    "expenses.policy.propose": "accountant",
    "expenses.vendor.manage": "accountant",
    "payments.cancellation.approve": "treasurer",
    "payments.deposit.confirm": "treasurer accountant",
    "payments.receipt.read": "chairman secretary treasurer accountant auditor",
    "payments.receipt.record": "accountant",
    "payments.reconciliation.complete": "treasurer",
    "payments.reconciliation.prepare": "accountant",
    "payments.statement.import": "accountant",
    "payments.statement.read": "chairman treasurer accountant auditor",
    "complaints.complaint.manage": "society_admin secretary facility_manager",
    "complaints.complaint.read": f"society_admin {COMMITTEE} facility_manager",
    "complaints.complaint.work": "society_admin secretary facility_manager society_staff",
    "complaints.home.create": "owner tenant family_member",
    "complaints.rule.manage": "society_admin secretary",
    "committee.holding.approve": "chairman secretary treasurer",
    "committee.holding.cancel": "society_admin",
    "committee.holding.confirm": "chairman",
    "committee.holding.create": "society_admin secretary",
    "committee.holding.read": f"society_admin {COMMITTEE}",
    "committee.term.manage": "society_admin secretary",
    "documents.document.manage": "society_admin secretary",
    "documents.document.read": f"society_admin {COMMITTEE}",
    "documents.flat.read": "society_admin secretary owner tenant",
    "people.contact.read": "society_admin secretary",
    "people.document.record": "secretary",
    "people.name.read": f"society_admin {COMMITTEE} accountant auditor facility_manager",
    "people.party.read": f"society_admin {COMMITTEE}",
    "people.party.update": "society_admin secretary",
    "people.representation.approve": "secretary",
    "people.representation.create": "society_admin",
    "people.representation.read": "society_admin chairman secretary",
    "privacy.consent.read": "society_admin chairman secretary",
    "privacy.deletion.approve": "chairman",
    "privacy.deletion.propose": "society_admin secretary",
    "privacy.deletion.read": "society_admin chairman secretary",
    "privacy.deletion.stop": "society_admin chairman secretary",
    "property.delegation.manage": "owner tenant",
    "property.household.manage": "society_admin secretary owner tenant family_member",
    "property.member.manage": "secretary",
    "property.member.read": f"society_admin {COMMITTEE} auditor",
    "property.occupancy.manage": "society_admin secretary",
    "property.parking.manage": "society_admin secretary",
    "property.register.approve": "secretary",
    "property.register.import": "society_admin",
    "property.register.read": f"society_admin {COMMITTEE} accountant",
    "property.register.update": "society_admin secretary",
    "property.vehicle.manage": "society_admin secretary owner tenant family_member",
    "visitors.entry.read": "society_admin secretary facility_manager",
    "visitors.entry.record": "security_guard",
    "visitors.gate.manage": "society_admin secretary facility_manager",
    "visitors.helper.manage": "society_admin secretary facility_manager",
    "visitors.household.manage": "owner tenant family_member",
    "visitors.incident.close": "secretary facility_manager",
    "visitors.incident.read": (
        "society_admin chairman secretary committee_member facility_manager"
    ),
    "visitors.incident.report": "security_guard",
    "residency.application.approve": "chairman secretary",
    "residency.application.confirm": "society_admin secretary owner",
    "residency.application.create": "society_admin secretary owner",
    "residency.application.process": "society_admin secretary",
    "residency.application.read": f"society_admin {COMMITTEE} owner",
    "society.profile.read": f"society_admin {COMMITTEE} accountant auditor facility_manager",
    "society.profile.update": "society_admin",
    "society.structure.read": f"society_admin {COMMITTEE} accountant auditor facility_manager",
    "society.structure.manage": "society_admin",
    "system.check.create": "society_admin",
    "system.job.read": "society_admin",
}


def test_each_role_has_exactly_the_agreed_permissions() -> None:
    assert MATRIX.keys() | MEMBER_PERMISSIONS == PERMISSIONS.keys()
    for permission, roles in MATRIX.items():
        holders = {role for role, granted in ROLE_PERMISSIONS.items() if permission in granted}
        assert holders == set(roles.split()), permission


def test_a_society_administrator_has_no_permission_over_money() -> None:
    money = {"accounting", "billing", "payments", "expenses"}
    for permission in ROLE_PERMISSIONS[RoleKey.SOCIETY_ADMIN]:
        assert permission.split(".")[0] not in money


def test_nobody_both_prepares_and_approves_in_the_books() -> None:
    for prepare, approve in (
        ("accounting.journal.create", "accounting.journal.post"),
        ("accounting.period.prepare", "accounting.period.close"),
        ("billing.opening.prepare", "billing.opening.approve"),
        ("billing.run.prepare", "billing.run.approve"),
        ("billing.adjustment.prepare", "billing.adjustment.approve"),
        ("billing.adjustment.prepare", "billing.adjustment.second"),
        ("billing.adjustment.approve", "billing.adjustment.second"),
        ("payments.receipt.record", "payments.cancellation.approve"),
        ("payments.reconciliation.prepare", "payments.reconciliation.complete"),
        ("expenses.vendor.manage", "expenses.bank.approve"),
        ("expenses.budget.prepare", "expenses.budget.approve"),
        ("expenses.invoice.prepare", "expenses.invoice.approve"),
        ("expenses.invoice.approve", "expenses.invoice.second"),
        ("expenses.payment.prepare", "expenses.payment.approve"),
        ("expenses.payment.approve", "expenses.payment.second"),
        ("expenses.policy.propose", "expenses.policy.approve"),
        ("privacy.deletion.propose", "privacy.deletion.approve"),
    ):
        for role, granted in ROLE_PERMISSIONS.items():
            assert not {prepare, approve} <= granted, role


def test_an_auditor_reads_and_changes_nothing() -> None:
    assert ROLE_PERMISSIONS[RoleKey.AUDITOR] >= {"accounting.journal.read", "property.member.read"}
    for permission in ROLE_PERMISSIONS[RoleKey.AUDITOR]:
        assert permission.split(".")[2] in ("read", "export"), permission
        assert PERMISSIONS[permission].when_suspended, permission


def test_the_grant_rules_can_be_carried_out() -> None:
    assert RoleKey.OWNER not in GRANT_RULES
    for role, rule in GRANT_RULES.items():
        for proposer in rule.proposers:
            assert "access.assignment.create" in ROLE_PERMISSIONS[proposer], role
        for approver in rule.approvers:
            assert "access.assignment.approve" in ROLE_PERMISSIONS[approver], role


def test_a_role_for_one_flat_says_nothing_about_another_or_the_society() -> None:
    flat, other = Scope("unit", uuid.uuid7()), Scope("unit", uuid.uuid7())
    held = [HeldRole(RoleKey.CHAIRMAN, scope=flat)]
    assert allows(held, "audit.record.read", flat)
    assert not allows(held, "audit.record.read", other)
    assert not allows(held, "audit.record.read", None)
    assert society_permissions(held) == MEMBER_PERMISSIONS


def test_a_representative_has_only_the_stated_powers(town: Town) -> None:
    """A company owns a flat, and a person acts for it. The records of this come in phase F2."""
    society, flat, company = town.society(), Scope("unit", uuid.uuid7()), uuid.uuid7()
    member = town.person(ASHA, society)

    class Representations:
        def roles_of(self, *_: object) -> Sequence[HeldRole]:
            powers = frozenset({"access.membership.read"})
            return [HeldRole(RoleKey.CHAIRMAN, flat, powers, acting_for=company)]

    control = AccessControl([Representations()])
    with town.app_db.society_transaction(context_for(society, member.user_id), control) as uow:
        uow.authorise("access.membership.read", flat)
        for permission, target in (
            ("audit.record.read", flat),
            ("access.membership.read", Scope("unit", uuid.uuid7())),
            ("access.membership.read", None),
            ("no.such.permission", flat),
        ):
            with pytest.raises(PermissionDenied):
                uow.authorise(permission, target)


# Several societies


def test_one_person_has_different_roles_in_two_societies(town: Town) -> None:
    green, lake, elsewhere = town.society("Green Park"), town.society("Lake View"), town.society()
    asha = town.person(ASHA, green, "society_admin")
    add_member(town.app_db, lake, asha.user_id)
    mine = asha.send("GET", "/me/societies").json()["items"]
    assert [(s["society_id"], s["name"], s["status"]) for s in mine] == [
        (str(green), "Green Park", "active"),
        (str(lake), "Lake View", "active"),
    ]
    assert "audit.record.read" in asha.permissions(green)
    assert asha.permissions(lake) == MEMBER_PERMISSIONS
    ok(asha.inside(green, "GET", "/audit-records"))
    refused(asha.inside(lake, "GET", "/audit-records"), 403, "access.denied")
    refused(asha.inside(elsewhere, "GET", "/capabilities"), 404, "resource.not_found")


def test_a_removed_role_and_a_removed_member_are_refused_on_the_next_request(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    bimal = town.person(BIMAL, society, "society_admin")
    ok(bimal.inside(society, "GET", "/audit-records"))
    listed = asha.inside(society, "GET", "/role-assignments").json()["items"]
    (his,) = [row for row in listed if row["membership_id"] == str(bimal.membership)]
    ok(asha.inside(society, "POST", f"/role-assignments/{his['id']}/end", WHY))
    refused(bimal.inside(society, "GET", "/audit-records"), 403, "access.denied")
    again = asha.inside(society, "POST", f"/role-assignments/{his['id']}/end", WHY)
    refused(again, 409, "access.assignment_not_open")

    ok(asha.inside(society, "POST", f"/memberships/{bimal.membership}/end", WHY))
    refused(bimal.inside(society, "GET", "/capabilities"), 404, "resource.not_found")
    assert bimal.send("GET", "/me/societies").json()["items"] == []
    people = asha.inside(society, "GET", "/memberships").json()["items"]
    assert [person["id"] for person in people] == [str(asha.membership)]


# Appointments


def test_an_accountant_is_proposed_by_one_and_approved_by_another(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    bimal = town.person(BIMAL, society, "treasurer")
    chitra = town.person(CHITRA, society)
    devan = town.person(DEVAN, society, "chairman")
    proposal = ok(asha.propose(society, chitra, "accountant"))
    assert proposal.json()["status"] == "proposed"
    refused(asha.decide(society, proposal, "approve"), 403, "access.denied")
    refused(devan.decide(society, proposal, "approve"), 403, "access.appointment_not_allowed")
    refused(asha.propose(society, chitra, "accountant"), 409, "access.role_already_held")

    town.second_factor(bimal.session_id, fresh=False)
    refused(bimal.decide(society, proposal, "approve"), 401, "auth.step_up_needed")
    town.second_factor(bimal.session_id, fresh=True)
    decided = ok(bimal.decide(society, proposal, "approve")).json()
    assert (decided["status"], decided["role"]) == ("active", "accountant")
    refused(bimal.decide(society, proposal, "reject"), 409, "access.assignment_not_open")
    assert town.audited(society)[-2:] == [
        "access.assignment.proposed",
        "access.assignment.started",
    ]


def test_an_auditor_is_not_approved_by_the_treasurer_and_leaves_by_themselves(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    bimal = town.person(BIMAL, society, "treasurer")
    chitra = town.person(CHITRA, society)
    devan = town.person(DEVAN, society, "chairman")
    until = (town.clock.now() + timedelta(minutes=5)).isoformat()
    proposal = ok(asha.propose(society, chitra, "auditor", valid_until=until))
    refused(bimal.decide(society, proposal, "approve"), 403, "access.appointment_not_allowed")
    ok(devan.decide(society, proposal, "approve"))
    assert chitra.permissions(society) == MEMBER_PERMISSIONS | ROLE_PERMISSIONS[RoleKey.AUDITOR]
    town.clock.advance(timedelta(minutes=5))
    assert chitra.permissions(society) == MEMBER_PERMISSIONS


def test_a_rejected_proposal_gives_nothing_and_may_be_made_again(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    bimal = town.person(BIMAL, society, "secretary")
    chitra = town.person(CHITRA, society)
    proposal = ok(asha.propose(society, chitra, "facility_manager"))
    assert chitra.permissions(society) == MEMBER_PERMISSIONS
    assert ok(bimal.decide(society, proposal, "reject")).json()["status"] == "rejected"
    assert chitra.permissions(society) == MEMBER_PERMISSIONS
    ok(asha.propose(society, chitra, "facility_manager"))
    items = asha.inside(society, "GET", "/role-assignments?include_past=true").json()["items"]
    assert [item["status"] for item in items[:2]] == ["proposed", "rejected"]


def test_nobody_decides_about_themselves(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin", "secretary")
    bimal = town.person(BIMAL, society, "chairman")
    refused(asha.propose(society, asha, "security_guard"), 403, "access.own_role")
    about_bimal = ok(asha.propose(society, bimal, "society_admin"))
    refused(asha.decide(society, about_bimal, "approve"), 403, "access.second_person_needed")
    refused(bimal.decide(society, about_bimal, "approve"), 403, "access.own_role")
    end = f"/memberships/{asha.membership}/end"
    refused(asha.inside(society, "POST", end, WHY), 403, "access.own_role")


def test_a_role_from_a_register_cannot_be_given(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    bimal = town.person(BIMAL, society, "facility_manager")
    chitra = town.person(CHITRA, society)
    for role in ("owner", "chairman"):
        refused(asha.propose(society, chitra, role), 403, "access.appointment_not_allowed")
    refused(bimal.propose(society, chitra, "accountant"), 403, "access.appointment_not_allowed")
    assert ok(bimal.propose(society, chitra, "security_guard")).json()["status"] == "active"


def test_a_society_always_has_an_administrator(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    bimal = town.person(BIMAL, society, "chairman")
    chitra = town.person(CHITRA, society, "treasurer")
    # A second administrator with an end date does not allow the first one to be removed.
    until = (town.clock.now() + timedelta(days=30)).isoformat()
    temporary = ok(asha.propose(society, chitra, "society_admin", valid_until=until))
    ok(bimal.decide(society, temporary, "approve"))
    end = f"/memberships/{asha.membership}/end"
    refused(chitra.inside(society, "POST", end, WHY), 409, "access.last_administrator")
    assert "access.membership.read" in asha.permissions(society)


def test_two_administrators_cannot_remove_each_other_at_once(town: Town) -> None:
    society = town.society()
    people = [town.person(phone, society, "society_admin") for phone in (ASHA, BIMAL)]

    def remove(pair: tuple[Resident, Resident]) -> int:
        path = f"/memberships/{pair[1].membership}/end"
        return pair[0].inside(society, "POST", path, WHY).status_code

    with ThreadPoolExecutor(2) as threads:
        results = sorted(threads.map(remove, [(people[0], people[1]), (people[1], people[0])]))
    # The second one lost its role either before its request or while it waited.
    assert results[0] == 204
    assert results[1] in (403, 404, 409)


def test_a_role_ends_at_its_date(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    bimal = town.person(BIMAL, society, "secretary")
    chitra = town.person(CHITRA, society)
    past = town.clock.now().isoformat()
    refused(
        asha.propose(society, chitra, "facility_manager", valid_until=past), 422, "request.invalid"
    )
    until = (town.clock.now() + timedelta(minutes=5)).isoformat()
    proposal = ok(asha.propose(society, chitra, "facility_manager", valid_until=until))
    ok(bimal.decide(society, proposal, "approve"))
    assert "access.membership.read" in chitra.permissions(society)
    town.clock.advance(timedelta(minutes=5))
    assert chitra.permissions(society) == MEMBER_PERMISSIONS
    # The old row does not stand in the way of a new appointment.
    ok(asha.propose(society, chitra, "facility_manager"))


# Invitations


def test_an_invited_person_joins_without_any_role(town: Town) -> None:
    society = town.society("Green Park")
    asha = town.person(ASHA, society, "society_admin")
    sent = ok(asha.invite(society, BIMAL)).json()
    assert sent["contact_hint"] == "••••••0002"
    assert BIMAL not in asha.inside(society, "GET", "/invitations").text
    refused(asha.invite(society, f"+91{BIMAL}"), 409, "access.already_invited")
    refused(asha.invite(society, "12345"), 422, "request.invalid")

    chitra, bimal = town.person(CHITRA), town.person(BIMAL)
    assert chitra.offers() == []
    refused(chitra.accept(sent["id"]), 404, "resource.not_found")
    (offer,) = bimal.offers()
    assert (offer["id"], offer["society_name"]) == (sent["id"], "Green Park")
    assert ok(bimal.accept(offer["id"])).json() == {"society_id": str(society)}
    assert bimal.permissions(society) == MEMBER_PERMISSIONS
    refused(bimal.accept(offer["id"]), 409, "access.invitation_closed")
    assert (bimal.offers(), asha.inside(society, "GET", "/invitations").json()["items"]) == ([], [])


def test_an_invitation_can_be_declined_cancelled_or_run_out(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    bimal = town.person(BIMAL)
    declined = ok(asha.invite(society, BIMAL)).json()["id"]
    ok(bimal.send("POST", f"/me/invitations/{declined}/decline"))
    refused(bimal.accept(declined), 409, "access.invitation_closed")

    cancelled = ok(asha.invite(society, BIMAL)).json()["id"]
    ok(asha.inside(society, "POST", f"/invitations/{cancelled}/cancel"))
    refused(bimal.accept(cancelled), 409, "access.invitation_closed")

    ok(asha.invite(society, BIMAL))
    town.clock.advance(timedelta(days=14))
    asha, bimal = town.person(ASHA), town.person(BIMAL)
    assert bimal.offers() == []
    # An expired invitation makes room for a new one.
    ok(asha.invite(society, BIMAL))
    assert len(bimal.offers()) == 1
    refused(bimal.inside(society, "GET", "/capabilities"), 404, "resource.not_found")


def test_a_returning_member_starts_without_the_old_roles(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    bimal = town.person(BIMAL, society, "facility_manager")
    ok(asha.inside(society, "POST", f"/memberships/{bimal.membership}/end", WHY))
    ok(asha.invite(society, BIMAL))
    ok(bimal.accept(bimal.offers()[0]["id"]))
    assert bimal.permissions(society) == MEMBER_PERMISSIONS


# Setting a society up


def test_the_first_administrator_sets_the_society_up(town: Town) -> None:
    society = town.society("Green Park", status="onboarding")
    town.invite_first_administrator(society, DEVAN)
    # The contact was wrong. The correction withdraws the first invitation.
    town.invite_first_administrator(society, ASHA)
    asha, devan = town.person(ASHA), town.person(DEVAN)
    assert devan.offers() == []
    ok(asha.accept(asha.offers()[0]["id"]))
    assert asha.permissions(society) >= {"access.invitation.create", "access.assignment.create"}

    # How the first offices are filled is in test_committee.
    for phone in (BIMAL, CHITRA):
        ok(asha.invite(society, phone))
    bimal, chitra = town.person(BIMAL), town.person(CHITRA)
    for person in (bimal, chitra):
        ok(person.accept(person.offers()[0]["id"]))
    people = asha.inside(society, "GET", "/memberships").json()["items"]
    chitra.membership, bimal.membership = (uuid.UUID(person["id"]) for person in people[:2])
    assert ok(asha.propose(society, bimal, "security_guard")).json()["status"] == "active"
    assert ok(asha.propose(society, chitra, "accountant")).json()["status"] == "proposed"


def test_the_platform_cannot_add_an_administrator_to_a_running_society(town: Town) -> None:
    society = town.society()
    town.person(ASHA, society, "society_admin")
    town.invite_first_administrator(society, BIMAL)
    assert town.person(BIMAL).offers() == []


# Suspended and closed


def test_a_suspended_society_can_be_read_and_can_replace_its_administrator(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    bimal = town.person(BIMAL, society, "chairman")
    chitra, devan = town.person(CHITRA, society), town.person(DEVAN)
    ok(asha.invite(society, DEVAN))
    town.set_status(society, "suspended")

    capabilities = asha.inside(society, "GET", "/capabilities").json()
    assert capabilities["society_status"] == "suspended"
    assert "access.invitation.create" not in capabilities["permissions"]
    ok(asha.inside(society, "GET", "/audit-records"))
    refused(asha.invite(society, "9000000009"), 409, "society.suspended")
    refused(asha.propose(society, chitra, "security_guard"), 409, "society.suspended")
    refused(devan.accept(devan.offers()[0]["id"]), 409, "society.suspended")
    new = ok(asha.propose(society, chitra, "society_admin"))
    ok(bimal.decide(society, new, "approve"))
    ok(chitra.inside(society, "POST", f"/memberships/{asha.membership}/end", WHY))
    town.set_status(society, "active")
    ok(devan.accept(devan.offers()[0]["id"]))


def test_a_closed_society_accepts_nothing(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    bimal = town.person(BIMAL)
    ok(asha.invite(society, BIMAL))
    town.set_status(society, "closed")
    refused(asha.inside(society, "GET", "/memberships"), 409, "society.closed")
    refused(bimal.accept(bimal.offers()[0]["id"]), 409, "society.closed")


def test_system_work_is_not_stopped_by_missing_roles(town: Town) -> None:
    society = town.society(status="suspended")
    context = SocietyContext(society, SYSTEM, "test-request")
    with town.app_db.society_transaction(context, town.access.control) as uow:
        uow.authorise("access.invitation.create")
