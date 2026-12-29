"""The signed-in person's own account."""

import uuid

from fastapi import APIRouter

from app.core.http import StrictRoute, problem_responses
from app.modules.identity.api.dependencies import ServicesDep, UserDep
from app.modules.identity.api.schemas import (
    AuthenticatorCode,
    ConfirmContact,
    ContactInput,
    NewAuthenticatorView,
    NewPassword,
    ProfileView,
    RecoveryCodes,
    SentCodeView,
    SessionList,
    SessionView,
    StepUp,
)
from app.modules.identity.application.account import (
    confirm_contact_change,
    read_profile,
    request_contact_change,
    set_password,
)
from app.modules.identity.application.second_factor import (
    begin_authenticator,
    confirm_authenticator,
    remove_authenticator,
    step_up,
)
from app.modules.identity.application.sessions import end_session, list_sessions
from app.modules.identity.domain.rules import ClientKind

router = APIRouter(
    prefix="/api/v1/me",
    tags=["me"],
    route_class=StrictRoute,
    responses=problem_responses(400, 401, 409, 422, 429, 500, 503),
)


@router.get("", operation_id="getMyAccount", summary="Your own account")
def get_account(services: ServicesDep, user: UserDep) -> ProfileView:
    return ProfileView.model_validate(read_profile(services, user))


@router.get("/sessions", operation_id="listMySessions", summary="Your signed-in devices")
def get_sessions(services: ServicesDep, user: UserDep) -> SessionList:
    return SessionList(
        items=[
            SessionView(
                id=row.id,
                client=ClientKind(row.client),
                device_label=row.device_label,
                created_at=row.created_at,
                last_used_at=row.last_used_at,
                is_current=row.id == user.session_id,
            )
            for row in list_sessions(services, user)
        ]
    )


@router.post(
    "/sessions/{session_id}/end",
    status_code=204,
    operation_id="endMySession",
    summary="Sign one of your devices out",
    responses=problem_responses(404),
)
def post_end_session(services: ServicesDep, user: UserDep, session_id: uuid.UUID) -> None:
    end_session(services, user, session_id)


@router.post(
    "/contact-changes",
    status_code=202,
    operation_id="requestContactChange",
    summary="Send a code to a new phone number or email address",
)
def post_contact_change(services: ServicesDep, user: UserDep, body: ContactInput) -> SentCodeView:
    return SentCodeView.model_validate(request_contact_change(services, user, body.parsed()))


@router.post(
    "/contact-changes/confirm",
    status_code=204,
    operation_id="confirmContactChange",
    summary="Confirm the new contact with its code",
)
def post_contact_confirmation(services: ServicesDep, user: UserDep, body: ConfirmContact) -> None:
    confirm_contact_change(services, user, body.challenge_id, body.code)


@router.put(
    "/password", status_code=204, operation_id="setMyPassword", summary="Set or change the password"
)
def put_password(services: ServicesDep, user: UserDep, body: NewPassword) -> None:
    set_password(services, user, body.password.get_secret_value())


@router.post(
    "/authenticator",
    operation_id="beginAuthenticator",
    summary="Start to set up an authenticator app",
)
def post_authenticator(services: ServicesDep, user: UserDep) -> NewAuthenticatorView:
    return NewAuthenticatorView.model_validate(begin_authenticator(services, user))


@router.post(
    "/authenticator/confirm",
    operation_id="confirmAuthenticator",
    summary="Finish with the first code of the app",
)
def post_authenticator_confirmation(
    services: ServicesDep, user: UserDep, body: AuthenticatorCode
) -> RecoveryCodes:
    return RecoveryCodes(recovery_codes=confirm_authenticator(services, user, body.code))


@router.post(
    "/authenticator/remove",
    status_code=204,
    operation_id="removeAuthenticator",
    summary="Remove the authenticator app and the recovery codes",
)
def post_authenticator_removal(services: ServicesDep, user: UserDep) -> None:
    remove_authenticator(services, user)


@router.post(
    "/step-ups",
    status_code=204,
    operation_id="stepUp",
    summary="Confirm that it is you, for the next ten minutes",
)
def post_step_up(services: ServicesDep, user: UserDep, body: StepUp) -> None:
    step_up(services, user, body.code)
