"""Platform API process: /platform/v1. Runs with the `platform` database role."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import jwt
from fastapi import FastAPI

from app.core.clock import SystemClock
from app.core.config import PlatformApiSettings, load_platform_api_settings
from app.core.database import Database
from app.core.http import add_health, describe_problems, install_http
from app.core.logging import configure_logging
from app.entrypoints.composition import build_vault
from app.modules.platform.api.dependencies import PlatformServices
from app.modules.platform.api.routes import router
from app.modules.platform.application.staff_tokens import StaffTokens

DATABASE_ROLE = "platform"


def create_app(services: PlatformServices, *, show_docs: bool = False) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        services.database.require_role(DATABASE_ROLE)
        yield
        services.database.close()

    app = FastAPI(
        title="Housing Society Platform: Platform API",
        version="1",
        lifespan=lifespan,
        docs_url="/docs" if show_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if show_docs else None,
    )
    install_http(app)
    app.state.platform = services
    app.include_router(router)
    add_health(app, services.database)
    describe_problems(app)
    return app


def build(settings: PlatformApiSettings | None = None) -> FastAPI:
    settings = settings or load_platform_api_settings()
    configure_logging(settings.log_level)
    keys = jwt.PyJWKClient(settings.staff_keys_url, timeout=5)
    services = PlatformServices(
        database=Database(
            settings.database_url.get_secret_value(),
            process="platform-api",
            pool_size=settings.database_pool_size,
            pool_timeout=settings.database_pool_timeout_seconds,
        ),
        tokens=StaffTokens(
            issuer=settings.staff_issuer,
            audience=settings.staff_client_id,
            find_key=lambda token: keys.get_signing_key_from_jwt(token).key,
        ),
        vault=build_vault(settings),
        clock=SystemClock(),
    )
    return create_app(services, show_docs=settings.environment == "local")
