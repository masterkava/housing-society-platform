"""Shared HTTP behaviour: request ids, the problem format, and the verified society of a request."""

import re
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, Header, Path, Request, Response
from fastapi.dependencies.models import Dependant
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, GetJsonSchemaHandler
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import CoreSchema
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.access import AccessPolicy, Authenticator, Principal
from app.core.access import Scope as AccessScope
from app.core.clock import Clock
from app.core.context import Actor, SocietyContext
from app.core.database import (
    Database,
    SocietyUnitOfWork,
    UserUnitOfWork,
    enter_society,
    enter_user,
)
from app.core.errors import (
    Conflict,
    DomainError,
    FieldError,
    Invalid,
    NotFound,
    PermissionDenied,
    TooManyRequests,
    Unauthenticated,
    Unavailable,
)
from app.core.events import EnterSociety
from app.core.idempotency import IdempotencyKeyReused, fingerprint, run_once
from app.core.logging import add_to_log_context, get_logger, start_log_context
from app.core.paper import Paper, draw, file_name
from app.shared.identifiers import new_id

log = get_logger(__name__)

REQUEST_ID_HEADER = "X-Request-ID"
_ACCEPTABLE_REQUEST_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")


@dataclass(frozen=True)
class ApiServices:
    database: Database
    authenticator: Authenticator
    access: AccessPolicy
    clock: Clock


class ApiModel(BaseModel):
    """Base for request and response bodies. Unknown fields in a request are refused."""

    model_config = ConfigDict(extra="forbid", from_attributes=True)

    @classmethod
    def __get_pydantic_json_schema__(
        cls, core_schema: CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        """A client must ignore fields it does not know, so that a response may get new ones."""
        schema = handler(core_schema)
        if handler.mode == "serialization":
            handler.resolve_ref_schema(schema).pop("additionalProperties", None)
        return schema


# Problem details (RFC 9457)


class ProblemField(ApiModel):
    field: str
    code: str
    message: str


class Problem(ApiModel):
    type: str
    title: str
    status: int
    code: str
    request_id: str
    detail: str | None = None
    errors: list[ProblemField] = []


_STATUS: tuple[tuple[type[DomainError], int], ...] = (
    (Unauthenticated, 401),
    (PermissionDenied, 403),
    (NotFound, 404),
    (Conflict, 409),
    (Invalid, 422),
    (IdempotencyKeyReused, 422),
    (TooManyRequests, 429),
    (Unavailable, 503),
)

_PROBLEM_DESCRIPTIONS = {
    400: "Malformed request",
    401: "Not signed in",
    403: "Not allowed",
    404: "Not found, or not visible to the caller",
    409: "Not possible in the current state",
    422: "Not valid",
    429: "Too many attempts",
    500: "Unexpected error",
    503: "Temporarily unavailable",
}


def problem_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    return {
        status: {
            "description": _PROBLEM_DESCRIPTIONS[status],
            "content": {
                "application/problem+json": {"schema": {"$ref": "#/components/schemas/Problem"}}
            },
        }
        for status in statuses
    }


PROBLEM_RESPONSES = problem_responses(400, 401, 403, 404, 422, 500, 503)


def problem_response(
    request: Request,
    *,
    status: int,
    code: str,
    title: str,
    detail: str | None = None,
    fields: tuple[FieldError, ...] = (),
    retry_after_seconds: int | None = None,
) -> JSONResponse:
    problem = Problem(
        type=f"urn:hsp:problem:{code}",
        title=title,
        status=status,
        code=code,
        detail=detail,
        request_id=request.state.request_id,
        errors=[ProblemField(field=f.field, code=f.code, message=f.message) for f in fields],
    )
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else {}
    if retry_after_seconds is not None:
        headers["Retry-After"] = str(retry_after_seconds)
    return JSONResponse(
        problem.model_dump(exclude_none=True),
        status_code=status,
        media_type="application/problem+json",
        headers=headers,
    )


def _domain_error(request: Request, error: Exception) -> Response:
    assert isinstance(error, DomainError)
    status = next((status for kind, status in _STATUS if isinstance(error, kind)), 422)
    return problem_response(
        request,
        status=status,
        code=error.code,
        title=error.title,
        detail=error.detail,
        fields=error.fields,
        retry_after_seconds=(
            error.retry_after_seconds if isinstance(error, TooManyRequests) else None
        ),
    )


def _validation_error(request: Request, error: Exception) -> Response:
    assert isinstance(error, RequestValidationError)
    problems = error.errors()
    malformed = any(item["type"] == "json_invalid" for item in problems)
    # The submitted value is left out: it may be personal data or a secret.
    fields = tuple(
        FieldError(
            field=".".join(str(part) for part in item["loc"]),
            code=item["type"],
            message=item["msg"],
        )
        for item in problems
    )
    return problem_response(
        request,
        status=400 if malformed else 422,
        code="request.malformed" if malformed else Invalid.code,
        title="The request could not be read" if malformed else Invalid.title,
        fields=fields,
    )


def _http_error(request: Request, error: Exception) -> Response:
    assert isinstance(error, HTTPException)
    known = {404: (NotFound.code, NotFound.title), 405: ("request.method", "Method not allowed")}
    code, title = known.get(error.status_code, ("request.refused", "The request was refused"))
    return problem_response(request, status=error.status_code, code=code, title=title)


def _unavailable(request: Request, error: Exception) -> Response:
    log.error("database_unavailable", exc_info=error)
    return problem_response(
        request,
        status=503,
        code="service.unavailable",
        title="The service is temporarily unavailable",
    )


def _unexpected(request: Request, error: Exception) -> JSONResponse:
    log.error("unhandled_error", exc_info=error)
    return problem_response(
        request, status=500, code="service.error", title="Something went wrong on our side"
    )


# Middleware


class RequestContextMiddleware:
    """Outermost layer: request id, access log, and the last catch for unexpected errors."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        request = Request(scope)
        offered = request.headers.get(REQUEST_ID_HEADER, "")
        request_id = offered if _ACCEPTABLE_REQUEST_ID.match(offered) else str(new_id())
        request.state.request_id = request_id
        start_log_context(request_id=request_id)
        started = time.perf_counter()
        status = 500
        response_started = False

        async def send_with_headers(message: Message) -> None:
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status = message["status"]
                message["headers"] = [
                    *message.get("headers", []),
                    (REQUEST_ID_HEADER.lower().encode(), request_id.encode()),
                    (b"cache-control", b"no-store"),
                    (b"x-content-type-options", b"nosniff"),
                ]
            await send(message)

        try:
            await self._app(scope, receive, send_with_headers)
        except Exception as error:
            if response_started:
                raise
            await _unexpected(request, error)(scope, receive, send_with_headers)
        finally:
            route = scope.get("route")
            log.info(
                "request",
                method=scope["method"],
                # The template, not the address: addresses can contain tokens.
                route=getattr(route, "path_format", None),
                status=status,
                duration_ms=round((time.perf_counter() - started) * 1000, 1),
            )


def all_dependants(dependant: Dependant) -> Iterator[Dependant]:
    yield dependant
    for child in dependant.dependencies:
        yield from all_dependants(child)


class StrictRoute(APIRoute):
    """Refuses query parameters the operation does not declare, `society_id` among them."""

    def get_route_handler(self) -> Callable[[Request], Any]:
        handler = super().get_route_handler()
        allowed = {
            parameter.alias
            for dependant in all_dependants(self.dependant)
            for parameter in dependant.query_params
        }

        async def strict_handler(request: Request) -> Response:
            unknown = sorted(set(request.query_params) - allowed)
            if unknown:
                raise Invalid(
                    fields=[
                        FieldError(f"query.{name[:50]}", "extra_forbidden", "Unknown parameter")
                        for name in unknown
                    ]
                )
            response: Response = await handler(request)
            return response

        return strict_handler


def install_http(app: FastAPI) -> None:
    """Behaviour that every API surface shares."""
    app.add_exception_handler(DomainError, _domain_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(HTTPException, _http_error)
    app.add_exception_handler(OperationalError, _unavailable)
    app.add_exception_handler(PoolTimeout, _unavailable)
    app.add_middleware(RequestContextMiddleware)


def add_health(app: FastAPI, *databases: Database) -> None:
    @app.get("/health/live", include_in_schema=False)
    def live() -> Response:
        return Response(status_code=204)

    @app.get("/health/ready", include_in_schema=False)
    def ready() -> Response:
        for database in databases:
            database.ping()
        return Response(status_code=204)


def describe_problems(app: FastAPI) -> None:
    """Adds the problem format to the generated contract."""

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
            problem = Problem.model_json_schema(
                ref_template="#/components/schemas/{model}", mode="serialization"
            )
            nested = problem.pop("$defs")
            schema["components"]["schemas"] |= {**nested, "Problem": problem}
            app.openapi_schema = schema
        return app.openapi_schema

    app.openapi = openapi  # type: ignore[method-assign]


# The society of a request

_bearer = HTTPBearer(auto_error=False, description="Access token of a signed-in user")


def _services(request: Request) -> ApiServices:
    services: ApiServices = request.app.state.services
    return services


BearerCredentials = Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]


def authenticate(request: Request, credentials: HTTPAuthorizationCredentials | None) -> Principal:
    """Checks the token only. The caller must still check the session, in its own transaction."""
    authenticator = _services(request).authenticator
    principal = authenticator.authenticate(credentials.credentials) if credentials else None
    if principal is None:
        raise Unauthenticated
    add_to_log_context(user_id=principal.user_id)
    return principal


def _user_transaction(request: Request, credentials: BearerCredentials) -> Iterator[UserUnitOfWork]:
    services = _services(request)
    principal = authenticate(request, credentials)
    with services.database.transaction() as session:
        enter_user(session, principal.user_id)
        if not services.authenticator.is_session_active(session, principal):
            raise Unauthenticated
        yield UserUnitOfWork(
            session,
            principal.user_id,
            principal.session_id,
            request.state.request_id,
            services.access,
        )


def as_user() -> Any:
    """For operations on what belongs to the signed-in person, in no particular society."""
    return Depends(_user_transaction, scope="function")


class _InSociety:
    """Dependency that turns the society in the path into a verified transaction.

    The path value is only a request. Membership is checked first, and an unknown society and a
    society the user does not belong to give the same 404.

    `permission` is what the use case must check. If it finishes without doing so, the
    transaction is rolled back, so a forgotten check can never succeed.
    """

    def __init__(self, permission: str) -> None:
        self.permission = permission

    def _enter(
        self,
        society_id: uuid.UUID,
        request: Request,
        credentials: HTTPAuthorizationCredentials | None,
    ) -> Iterator[SocietyUnitOfWork]:
        services = _services(request)
        principal = authenticate(request, credentials)
        with services.database.transaction() as session:
            enter_user(session, principal.user_id)
            if not services.authenticator.is_session_active(session, principal):
                raise Unauthenticated
            if not services.access.has_active_membership(session, principal.user_id, society_id):
                raise NotFound
            add_to_log_context(society_id=society_id)
            context = SocietyContext(
                society_id=society_id,
                actor=Actor(principal.user_id, principal.session_id),
                request_id=request.state.request_id,
            )
            uow = enter_society(session, context, services.access)
            yield uow
            uow.require_checked(self.permission)


# Declared as a path value, so a route without it in its path fails at start-up.
SocietyInPath = Annotated[uuid.UUID, Path()]


class SocietyTransaction(_InSociety):
    def __call__(
        self, society_id: SocietyInPath, request: Request, credentials: BearerCredentials
    ) -> Iterator[SocietyUnitOfWork]:
        yield from self._enter(society_id, request, credentials)


class SocietySteps(_InSociety):
    """For an operation that asks an outside service, which no transaction may wait for.

    It gets a way to open transactions, one before and one after the outside call. Each checks
    everything again. The first check happens here, before the body is looked at.
    """

    def __call__(
        self, society_id: SocietyInPath, request: Request, credentials: BearerCredentials
    ) -> EnterSociety:
        enter = contextmanager(self._enter)
        with enter(society_id, request, credentials) as uow:
            uow.authorise(self.permission)
        return lambda: enter(society_id, request, credentials)


PDF_RESPONSE: dict[int | str, dict[str, Any]] = {
    200: {
        "description": "The paper",
        "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}},
    }
}


def pdf_response(paper: Paper) -> Response:
    """Drawn here, after the transaction."""
    # A title in Devanagari has no place in this header. The app names the file itself.
    name = file_name(paper.title if paper.title.isascii() else "", paper.number)
    return Response(
        draw(paper),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{name}"',
            "Content-Security-Policy": "sandbox; default-src 'none'",
        },
    )


def society_router(tag: str) -> APIRouter:
    """Router for operations inside one society. The prefix is complete here, not added when the
    router is included, because `StrictRoute` must know which values belong to the path."""
    return APIRouter(
        prefix="/api/v1/societies/{society_id}",
        tags=[tag],
        route_class=StrictRoute,
        responses=PROBLEM_RESPONSES,
    )


def in_society(permission: str) -> Any:
    # "function" scope commits before the response is sent, so a failed commit is reported.
    return Depends(SocietyTransaction(permission), scope="function")


def in_society_steps(permission: str) -> Any:
    return Depends(SocietySteps(permission))


def declared_permission(dependant: Dependant) -> str | None:
    """The permission an operation declares through `in_society` or `in_society_steps`."""
    for child in all_dependants(dependant):
        if isinstance(child.call, _InSociety):
            return child.call.permission
    return None


def get_clock(request: Request) -> Clock:
    return _services(request).clock


ClockDep = Annotated[Clock, Depends(get_clock)]


class IdempotentCommand:
    """Dependency for commands that must not act twice."""

    def __init__(
        self,
        request: Request,
        idempotency_key: Annotated[
            str, Header(min_length=8, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
        ],
    ) -> None:
        self._key = idempotency_key
        self._target = f"{request.method} {request.url.path}"
        self._clock = _services(request).clock

    def run[R: BaseModel](
        self,
        uow: SocietyUnitOfWork,
        permission: str,
        body: BaseModel | None,
        response_model: type[R],
        command: Callable[[], R],
        target: AccessScope | None = None,
    ) -> R:
        # Checked here as well, because a repeat does not reach the use case.
        uow.authorise(permission, target)
        return run_once(
            uow,
            key=self._key,
            request_fingerprint=fingerprint(self._target, jsonable_encoder(body)),
            response_model=response_model,
            command=command,
            clock=self._clock,
        )
