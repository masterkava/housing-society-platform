"""Society API process: /api/v1. Runs with the `app` database role."""

from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Response
from fastapi.openapi.utils import get_openapi

from app.core.access import AccessPolicy, DenyAll
from app.core.clock import Clock, SystemClock
from app.core.config import ApiSettings, load_api_settings
from app.core.crypto import FieldCipher, KeyedHash
from app.core.database import Database
from app.core.http import ApiServices, Problem, install_http
from app.core.logging import configure_logging
from app.modules.audit.api.routes import router as audit_router
from app.modules.identity.api.auth_routes import router as auth_router
from app.modules.identity.api.dependencies import IdentityHttp
from app.modules.identity.api.me_routes import router as me_router
from app.modules.identity.application.access_tokens import AccessTokens
from app.modules.identity.application.passwords import Passwords
from app.modules.identity.application.services import (
    BreachedPasswords,
    CodeBudget,
    IdentityServices,
)
from app.modules.identity.infrastructure.breached_passwords import PwnedPasswords
from app.modules.identity.public import SessionAuthenticator
from app.modules.notifications.public import AccountMessenger, Channel, MessageProvider
from app.modules.system.api.routes import router as system_router

DATABASE_ROLE = "app"
IDENTITY_ROLE = "identity"


def create_app(
    services: ApiServices, identity: IdentityHttp, *, show_docs: bool = False
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        services.database.require_role(DATABASE_ROLE)
        identity.services.database.require_role(IDENTITY_ROLE)
        yield
        services.database.close()
        identity.services.database.close()

    app = FastAPI(
        title="Housing Society Platform: Society API",
        version="1",
        lifespan=lifespan,
        docs_url="/docs" if show_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if show_docs else None,
    )
    install_http(app, services)
    app.state.identity = identity

    app.include_router(auth_router)
    app.include_router(me_router)
    app.include_router(audit_router)
    app.include_router(system_router)

    @app.get("/health/live", include_in_schema=False)
    def live() -> Response:
        return Response(status_code=204)

    @app.get("/health/ready", include_in_schema=False)
    def ready() -> Response:
        services.database.ping()
        identity.services.database.ping()
        return Response(status_code=204)

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
            problem = Problem.model_json_schema(ref_template="#/components/schemas/{model}")
            nested = problem.pop("$defs")
            schema["components"]["schemas"] |= {**nested, "Problem": problem}
            app.openapi_schema = schema
        return app.openapi_schema

    app.openapi = openapi  # type: ignore[method-assign]
    return app


def build_identity(
    settings: ApiSettings,
    database: Database,
    clock: Clock,
    providers: Mapping[Channel, Sequence[MessageProvider]],
    breached: BreachedPasswords,
) -> IdentityHttp:
    services = IdentityServices(
        database=database,
        clock=clock,
        cipher=FieldCipher([key.get_secret_value() for key in settings.field_encryption_keys]),
        hashes=KeyedHash(settings.lookup_hash_key.get_secret_value()),
        tokens=AccessTokens([key.get_secret_value() for key in settings.access_token_keys]),
        passwords=Passwords(),
        breached=breached,
        messenger=AccountMessenger(database, providers, clock),
        code_budget=CodeBudget(settings.codes_per_hour_alarm, settings.codes_per_hour_stop),
    )
    return IdentityHttp(services, frozenset(settings.web_origins))


def build(
    settings: ApiSettings | None = None,
    access: AccessPolicy | None = None,
    providers: Mapping[Channel, Sequence[MessageProvider]] | None = None,
    breached: BreachedPasswords | None = None,
) -> FastAPI:
    settings = settings or load_api_settings()
    configure_logging(settings.log_level)

    def connect(url: str, process: str) -> Database:
        return Database(
            url,
            process=process,
            pool_size=settings.database_pool_size,
            pool_timeout=settings.database_pool_timeout_seconds,
        )

    clock = SystemClock()
    identity = build_identity(
        settings,
        connect(settings.identity_database_url.get_secret_value(), "api-identity"),
        clock,
        # No SMS or email provider is chosen yet, so outside local work no code can be sent.
        providers or {},
        breached or PwnedPasswords(),
    )
    services = ApiServices(
        database=connect(settings.database_url.get_secret_value(), "api"),
        authenticator=SessionAuthenticator(identity.services.tokens, clock),
        # The access module will replace this. Until then nobody gets into a society.
        access=access or DenyAll(),
        clock=clock,
    )
    return create_app(services, identity, show_docs=settings.environment == "local")
