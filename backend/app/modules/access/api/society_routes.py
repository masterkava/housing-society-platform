"""People, invitations and roles of one society."""

import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from app.core.database import SocietyUnitOfWork
from app.core.errors import FieldError, Invalid
from app.core.fields import Cursor, Limit
from app.core.http import ClockDep, in_society, problem_responses, society_router
from app.modules.access.api.schemas import (
    AssignmentInput,
    AssignmentPage,
    AssignmentView,
    CapabilitiesView,
    InvitationInput,
    InvitationPage,
    InvitationView,
    ListedAssignment,
    MembershipPage,
    MembershipView,
    ReasonInput,
    RoleList,
    RoleView,
)
from app.modules.access.application.assignments import (
    DECIDE,
    END_ASSIGNMENT,
    END_MEMBERSHIP,
    PROPOSE,
    READ_ASSIGNMENTS,
    READ_MEMBERSHIPS,
    Appointment,
    decide_assignment,
    end_assignment,
    end_membership,
    list_assignments,
    list_memberships,
    propose_assignment,
)
from app.modules.access.application.capabilities import READ_CAPABILITIES, read_capabilities
from app.modules.access.application.invitations import (
    CANCEL_INVITATION,
    INVITE,
    READ_INVITATIONS,
    cancel_invitation,
    invite,
    list_invitations,
)
from app.modules.access.application.policy import AccessControl
from app.modules.access.domain.catalogue import FOR_ONE_BUILDING, GRANT_RULES, ROLE_PERMISSIONS
from app.modules.access.infrastructure.tables import Invitation
from app.modules.identity.public import Contact, ContactVault, NotAContact
from app.shared.pagination import DEFAULT_PAGE_SIZE

router = society_router("access")
CONFLICT = problem_responses(409)


@dataclass(frozen=True)
class AccessHttp:
    control: AccessControl
    vault: ContactVault


def get_access(request: Request) -> AccessHttp:
    access: AccessHttp = request.app.state.access
    return access


AccessDep = Annotated[AccessHttp, Depends(get_access)]


@router.get(
    "/capabilities", operation_id="getCapabilities", summary="What you may do in this society"
)
def get_capabilities(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_CAPABILITIES)], access: AccessDep
) -> CapabilitiesView:
    return CapabilitiesView.model_validate(read_capabilities(uow, access.control))


@router.get("/memberships", operation_id="listMemberships", summary="People with access")
def get_memberships(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_MEMBERSHIPS)],
    limit: Limit = DEFAULT_PAGE_SIZE,
    cursor: Cursor = None,
) -> MembershipPage:
    page = list_memberships(uow, limit=limit, cursor=cursor)
    return MembershipPage(
        items=[MembershipView.model_validate(row) for row in page.items],
        next_cursor=page.next_cursor,
    )


@router.post(
    "/memberships/{membership_id}/end",
    status_code=204,
    operation_id="endMembership",
    summary="Take away all access of a person",
    responses=CONFLICT,
)
def post_end_membership(
    uow: Annotated[SocietyUnitOfWork, in_society(END_MEMBERSHIP)],
    clock: ClockDep,
    membership_id: uuid.UUID,
    body: ReasonInput,
) -> None:
    end_membership(uow, clock, membership_id, body.reason)


def _view(invitation: Invitation, vault: ContactVault) -> InvitationView:
    return InvitationView(
        id=invitation.id,
        display_name=invitation.display_name,
        contact_kind=invitation.contact_kind,
        contact_hint=vault.hint(invitation.contact_kind, invitation.contact_encrypted),
        created_at=invitation.created_at,
        expires_at=invitation.expires_at,
    )


@router.get("/invitations", operation_id="listInvitations", summary="Open invitations")
def get_invitations(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_INVITATIONS)],
    access: AccessDep,
    limit: Limit = DEFAULT_PAGE_SIZE,
    cursor: Cursor = None,
) -> InvitationPage:
    page = list_invitations(uow, limit=limit, cursor=cursor)
    return InvitationPage(
        items=[_view(row, access.vault) for row in page.items], next_cursor=page.next_cursor
    )


@router.post(
    "/invitations",
    status_code=201,
    operation_id="createInvitation",
    summary="Invite a person by phone number or email address",
    responses=CONFLICT,
)
def post_invitation(
    uow: Annotated[SocietyUnitOfWork, in_society(INVITE)],
    access: AccessDep,
    clock: ClockDep,
    body: InvitationInput,
) -> InvitationView:
    try:
        contact = Contact.parse(body.contact_kind, body.contact)
    except NotAContact as error:
        raise Invalid(
            fields=[FieldError("body.contact", f"{body.contact_kind}_invalid", str(error))]
        ) from error
    return _view(invite(uow, clock, access.vault, body.display_name, contact), access.vault)


@router.post(
    "/invitations/{invitation_id}/cancel",
    status_code=204,
    operation_id="cancelInvitation",
    summary="Withdraw an invitation",
    responses=CONFLICT,
)
def post_cancel_invitation(
    uow: Annotated[SocietyUnitOfWork, in_society(CANCEL_INVITATION)],
    clock: ClockDep,
    invitation_id: uuid.UUID,
) -> None:
    cancel_invitation(uow, clock, invitation_id)


@router.get("/roles", operation_id="listRoles", summary="Roles, and who may appoint to them")
def get_roles(uow: Annotated[SocietyUnitOfWork, in_society(READ_ASSIGNMENTS)]) -> RoleList:
    uow.authorise(READ_ASSIGNMENTS)
    return RoleList(
        items=[
            RoleView(
                role=role,
                permissions=sorted(ROLE_PERMISSIONS[role]),
                proposed_by=sorted(rule.proposers),
                approved_by=sorted(rule.approvers),
                for_one_building=role in FOR_ONE_BUILDING,
            )
            for role, rule in GRANT_RULES.items()
        ]
    )


@router.get(
    "/role-assignments", operation_id="listRoleAssignments", summary="Appointments, newest first"
)
def get_assignments(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_ASSIGNMENTS)],
    include_past: bool = False,
    limit: Limit = DEFAULT_PAGE_SIZE,
    cursor: Cursor = None,
) -> AssignmentPage:
    page = list_assignments(uow, limit=limit, cursor=cursor, only_open=not include_past)
    return AssignmentPage(
        items=[
            ListedAssignment(
                **AssignmentView.model_validate(assignment).model_dump(), display_name=name
            )
            for assignment, name in page.items
        ],
        next_cursor=page.next_cursor,
    )


@router.post(
    "/role-assignments",
    status_code=201,
    operation_id="proposeRoleAssignment",
    summary="Appoint a person, or propose it where a second person must agree",
    responses=CONFLICT,
)
def post_assignment(
    uow: Annotated[SocietyUnitOfWork, in_society(PROPOSE)], clock: ClockDep, body: AssignmentInput
) -> AssignmentView:
    new = Appointment(body.membership_id, body.role, body.reason, body.valid_until, body.node_id)
    return AssignmentView.model_validate(propose_assignment(uow, clock, new))


@router.post(
    "/role-assignments/{assignment_id}/approve",
    operation_id="approveRoleAssignment",
    summary="Agree to a proposed appointment",
    responses=CONFLICT,
)
def post_approve(
    uow: Annotated[SocietyUnitOfWork, in_society(DECIDE)],
    clock: ClockDep,
    assignment_id: uuid.UUID,
    body: ReasonInput,
) -> AssignmentView:
    return AssignmentView.model_validate(
        decide_assignment(uow, clock, assignment_id, approve=True, reason=body.reason)
    )


@router.post(
    "/role-assignments/{assignment_id}/reject",
    operation_id="rejectRoleAssignment",
    summary="Refuse a proposed appointment",
    responses=CONFLICT,
)
def post_reject(
    uow: Annotated[SocietyUnitOfWork, in_society(DECIDE)],
    clock: ClockDep,
    assignment_id: uuid.UUID,
    body: ReasonInput,
) -> AssignmentView:
    return AssignmentView.model_validate(
        decide_assignment(uow, clock, assignment_id, approve=False, reason=body.reason)
    )


@router.post(
    "/role-assignments/{assignment_id}/end",
    status_code=204,
    operation_id="endRoleAssignment",
    summary="End an appointment, or withdraw a proposal",
    responses=CONFLICT,
)
def post_end_assignment(
    uow: Annotated[SocietyUnitOfWork, in_society(END_ASSIGNMENT)],
    clock: ClockDep,
    assignment_id: uuid.UUID,
    body: ReasonInput,
) -> None:
    end_assignment(uow, clock, assignment_id, body.reason)
