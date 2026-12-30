"""Society API process: /api/v1. Runs with the `app` database role."""

from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.clock import Clock, SystemClock
from app.core.config import ApiSettings, load_api_settings
from app.core.crypto import FieldCipher, KeyedHash
from app.core.database import Database
from app.core.http import ApiServices, add_health, describe_problems, install_http
from app.core.logging import configure_logging
from app.entrypoints.composition import (
    build_access,
    build_accounting,
    build_billing,
    build_privacy,
    build_property,
    build_vault,
)
from app.modules.access.api.dependencies import AccessHttp
from app.modules.access.api.me_routes import router as my_societies_router
from app.modules.access.api.society_routes import router as access_router
from app.modules.accounting.api.routes import router as accounting_router
from app.modules.announcements.api.routes import router as announcements_router
from app.modules.assets.api.routes import router as assets_router
from app.modules.audit.api.routes import router as audit_router
from app.modules.billing.api.bill_routes import router as bills_router
from app.modules.billing.api.routes import router as billing_router
from app.modules.committee.api.routes import router as committee_router
from app.modules.complaints.api.routes import router as complaints_router
from app.modules.documents.api.routes import router as documents_router
from app.modules.documents.public import FileStorage
from app.modules.expenses.api.routes import router as expenses_router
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
from app.modules.notifications.api.routes import router as notifications_router
from app.modules.notifications.public import AccountMessenger, Channel, MessageProvider
from app.modules.payments.api.bank_routes import router as bank_router
from app.modules.payments.api.routes import router as payments_router
from app.modules.people.api.routes import router as people_router
from app.modules.people.public import link_joined_person
from app.modules.privacy.api.routes import router as privacy_router
from app.modules.property.api.routes import router as property_router
from app.modules.residency.api.routes import router as residency_router
from app.modules.society.api.routes import router as society_router
from app.modules.system.api.routes import router as system_router
from app.modules.visitors.api.gate_routes import router as gate_router
from app.modules.visitors.api.helper_routes import router as helpers_router
from app.modules.visitors.api.routes import router as visitors_router

DATABASE_ROLE = "app"
IDENTITY_ROLE = "identity"


def create_app(
    services: ApiServices,
    identity: IdentityHttp,
    access: AccessHttp,
    *,
    files: FileStorage | None = None,
    show_docs: bool = False,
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
    install_http(app)
    app.state.services = services
    app.state.identity = identity
    app.state.access = access
    app.state.accounting = build_accounting()
    app.state.billing = build_billing()
    app.state.property = build_property()
    app.state.privacy = build_privacy()
    app.state.files = files

    app.include_router(auth_router)
    app.include_router(me_router)
    app.include_router(my_societies_router)
    app.include_router(access_router)
    app.include_router(society_router)
    app.include_router(people_router)
    app.include_router(property_router)
    app.include_router(committee_router)
    app.include_router(documents_router)
    app.include_router(residency_router)
    app.include_router(complaints_router)
    app.include_router(accounting_router)
    app.include_router(billing_router)
    app.include_router(bills_router)
    app.include_router(payments_router)
    app.include_router(bank_router)
    app.include_router(announcements_router)
    app.include_router(assets_router)
    app.include_router(notifications_router)
    app.include_router(expenses_router)
    app.include_router(gate_router)
    app.include_router(visitors_router)
    app.include_router(helpers_router)
    app.include_router(privacy_router)
    app.include_router(audit_router)
    app.include_router(system_router)

    add_health(app, services.database, identity.services.database)
    describe_problems(app)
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
    providers: Mapping[Channel, Sequence[MessageProvider]] | None = None,
    breached: BreachedPasswords | None = None,
    files: FileStorage | None = None,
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
    access = AccessHttp(build_access(clock), build_vault(settings), link_joined_person)
    services = ApiServices(
        database=connect(settings.database_url.get_secret_value(), "api"),
        authenticator=SessionAuthenticator(identity.services.tokens, clock),
        access=access.control,
        clock=clock,
    )
    # No storage or malware scan is chosen yet, so outside local work every upload is refused.
    return create_app(
        services, identity, access, files=files, show_docs=settings.environment == "local"
    )
