"""The signed-in person's societies and invitations. No society is chosen yet."""

import uuid
from typing import Annotated

from fastapi import APIRouter

from app.core.database import UserUnitOfWork
from app.core.http import ClockDep, StrictRoute, as_user, problem_responses
from app.modules.access.api.dependencies import AccessDep
from app.modules.access.api.schemas import (
    AcceptedInvitation,
    MySocieties,
    MySocietyView,
    OfferedInvitations,
    OfferedInvitationView,
)
from app.modules.access.application.capabilities import list_my_societies
from app.modules.access.application.invitations import answer_invitation, list_offered

router = APIRouter(
    prefix="/api/v1/me",
    tags=["me"],
    route_class=StrictRoute,
    responses=problem_responses(400, 401, 404, 409, 422, 500, 503),
)

UserDep = Annotated[UserUnitOfWork, as_user()]


@router.get("/societies", operation_id="listMySocieties", summary="Societies you belong to")
def get_societies(user: UserDep) -> MySocieties:
    return MySocieties(
        items=[MySocietyView.model_validate(society) for society in list_my_societies(user)]
    )


@router.get(
    "/invitations", operation_id="listMyInvitations", summary="Open invitations addressed to you"
)
def get_invitations(user: UserDep, clock: ClockDep) -> OfferedInvitations:
    return OfferedInvitations(
        items=[OfferedInvitationView.model_validate(row) for row in list_offered(user, clock)]
    )


@router.post(
    "/invitations/{invitation_id}/accept",
    operation_id="acceptInvitation",
    summary="Join the society",
)
def post_accept(
    user: UserDep, access: AccessDep, clock: ClockDep, invitation_id: uuid.UUID
) -> AcceptedInvitation:
    return AcceptedInvitation(
        society_id=answer_invitation(user, clock, invitation_id, accept=True, joined=access.joined)
    )


@router.post(
    "/invitations/{invitation_id}/decline",
    status_code=204,
    operation_id="declineInvitation",
    summary="Refuse the invitation",
)
def post_decline(
    user: UserDep, access: AccessDep, clock: ClockDep, invitation_id: uuid.UUID
) -> None:
    answer_invitation(user, clock, invitation_id, accept=False, joined=access.joined)
