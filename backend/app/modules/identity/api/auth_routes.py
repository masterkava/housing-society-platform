"""Signing in. These are the only operations that work without an access token."""

from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Request, Response

from app.core.errors import PermissionDenied
from app.core.http import StrictRoute, problem_responses
from app.modules.identity.api.dependencies import (
    CallerDep,
    IdentityHttp,
    ServicesDep,
    get_identity,
)
from app.modules.identity.api.schemas import (
    CodeSignIn,
    ContactInput,
    PasswordSignIn,
    RefreshInput,
    SentCodeView,
    SignedInView,
    parse_contact,
)
from app.modules.identity.application.codes import send_code
from app.modules.identity.application.sessions import (
    Device,
    RefreshRefused,
    SignedIn,
    refresh_session,
    sign_out,
)
from app.modules.identity.application.sign_in import sign_in_with_code, sign_in_with_password
from app.modules.identity.domain.contact import ContactKind
from app.modules.identity.domain.rules import ClientKind

COOKIE = "__Secure-hsp_refresh"
COOKIE_PATH = "/api/v1/auth"

router = APIRouter(
    prefix="/api/v1/auth",
    tags=["auth"],
    route_class=StrictRoute,
    responses=problem_responses(400, 403, 422, 429, 500, 503),
)

IdentityDep = Annotated[IdentityHttp, Depends(get_identity)]
RefreshCookie = Annotated[str | None, Cookie(alias=COOKIE, include_in_schema=False)]


class OriginRefused(PermissionDenied):
    code = "auth.origin_refused"
    title = "This website may not sign people in"


def _require_known_origin(request: Request, identity: IdentityHttp) -> None:
    """Together with the SameSite rule of the cookie, this stops other websites from using it."""
    if request.headers.get("origin") not in identity.web_origins:
        raise OriginRefused


def _answer(response: Response, result: SignedIn) -> SignedInView:
    in_cookie = result.client is ClientKind.WEB
    if in_cookie:
        response.set_cookie(
            COOKIE,
            result.refresh_token,
            max_age=result.refresh_token_expires_in,
            path=COOKIE_PATH,
            secure=True,
            httponly=True,
            samesite="strict",
        )
    return SignedInView(
        user_id=result.user_id,
        session_id=result.session_id,
        access_token=result.access_token,
        access_token_expires_in=result.access_token_expires_in,
        refresh_token=None if in_cookie else result.refresh_token,
    )


@router.post(
    "/codes",
    status_code=202,
    operation_id="requestSignInCode",
    summary="Send a sign-in code to a phone or email address",
)
def request_code(body: ContactInput, services: ServicesDep, caller: CallerDep) -> SentCodeView:
    return SentCodeView.model_validate(send_code(services, caller, body.parsed()))


@router.post(
    "/code-sign-ins", operation_id="signInWithCode", summary="Sign in with a code that was sent"
)
def code_sign_in(
    body: CodeSignIn,
    request: Request,
    response: Response,
    identity: IdentityDep,
    caller: CallerDep,
) -> SignedInView:
    if body.client is ClientKind.WEB:
        _require_known_origin(request, identity)
    device = Device(body.client, body.device_label)
    return _answer(
        response,
        sign_in_with_code(identity.services, caller, body.challenge_id, body.code, device),
    )


@router.post(
    "/password-sign-ins",
    operation_id="signInWithPassword",
    summary="Sign in with an email address and password",
)
def password_sign_in(
    body: PasswordSignIn,
    request: Request,
    response: Response,
    identity: IdentityDep,
    caller: CallerDep,
) -> SignedInView:
    if body.client is ClientKind.WEB:
        _require_known_origin(request, identity)
    email = parse_contact(ContactKind.EMAIL, body.email, "body.email")
    return _answer(
        response,
        sign_in_with_password(
            identity.services,
            caller,
            email,
            body.password.get_secret_value(),
            Device(body.client, body.device_label),
        ),
    )


def _refresh_token(
    body: RefreshInput, cookie: str | None, request: Request, identity: IdentityHttp
) -> str | None:
    if body.refresh_token is not None:
        return body.refresh_token.get_secret_value()
    if cookie is not None:
        _require_known_origin(request, identity)
    return cookie


@router.post(
    "/token-refreshes",
    operation_id="refreshSession",
    summary="Exchange the refresh token for new tokens",
    responses=problem_responses(401),
)
def refresh(
    body: RefreshInput,
    request: Request,
    response: Response,
    identity: IdentityDep,
    caller: CallerDep,
    cookie: RefreshCookie = None,
) -> SignedInView:
    token = _refresh_token(body, cookie, request, identity)
    if token is None:
        raise RefreshRefused
    return _answer(response, refresh_session(identity.services, caller, token))


@router.post(
    "/sign-outs", status_code=204, operation_id="signOut", summary="End the session of this device"
)
def sign_out_device(
    body: RefreshInput,
    request: Request,
    response: Response,
    identity: IdentityDep,
    caller: CallerDep,
    cookie: RefreshCookie = None,
) -> None:
    token = _refresh_token(body, cookie, request, identity)
    if token is not None:
        sign_out(identity.services, caller, token)
    response.delete_cookie(COOKIE, path=COOKIE_PATH, secure=True, httponly=True, samesite="strict")
