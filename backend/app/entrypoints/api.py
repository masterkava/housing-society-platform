"""Society API process: /api/v1. Runs with the `app` database role."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Response
from fastapi.openapi.utils import get_openapi

from app.core.access import AccessPolicy, Authenticator, DenyAll
from app.core.clock import SystemClock
from app.core.config import Settings, load_settings
from app.core.database import Database
from app.core.http import ApiServices, Problem, install_http
from app.core.logging import configure_logging
from app.modules.audit.api.routes import router as audit_router
from app.modules.system.api.routes import router as system_router

DATABASE_ROLE = "app"


def create_app(services: ApiServices, *, show_docs: bool = False) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        services.database.require_role(DATABASE_ROLE)
        yield
        services.database.close()

    app = FastAPI(
        title="Housing Society Platform: Society API",
        version="1",
        lifespan=lifespan,
        docs_url="/docs" if show_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if show_docs else None,
    )
    install_http(app, services)

    app.include_router(audit_router)
    app.include_router(system_router)

    @app.get("/health/live", include_in_schema=False)
    def live() -> Response:
        return Response(status_code=204)

    @app.get("/health/ready", include_in_schema=False)
    def ready() -> Response:
        services.database.ping()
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


def build(
    settings: Settings | None = None,
    authenticator: Authenticator | None = None,
    access: AccessPolicy | None = None,
) -> FastAPI:
    settings = settings or load_settings()
    configure_logging(settings.log_level)
    deny = DenyAll()
    services = ApiServices(
        database=Database(
            settings.database_url.get_secret_value(),
            process="api",
            pool_size=settings.database_pool_size,
            pool_timeout=settings.database_pool_timeout_seconds,
        ),
        # F1 replaces both with the identity and access modules.
        authenticator=authenticator or deny,
        access=access or deny,
        clock=SystemClock(),
    )
    return create_app(services, show_docs=settings.environment == "local")
