import itertools
import os
import uuid
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy import Engine, create_engine, make_url
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.orm import Session

from app.core.access import Principal, Scope
from app.core.context import Actor, SocietyContext
from app.core.database import Base, Database
from app.core.errors import DomainError, PermissionDenied
from app.entrypoints.api import build_identity
from app.entrypoints.composition import build_access, build_vault
from app.entrypoints.provision_database import ROLES, provision
from app.modules.access.api.dependencies import AccessHttp
from app.modules.access.domain.catalogue import OFFICES
from app.modules.access.infrastructure.tables import RoleAssignment, SocietyMembership
from app.modules.committee.infrastructure.tables import OfficeHolding, Term
from app.modules.identity.api.dependencies import IdentityHttp
from app.modules.people.infrastructure.tables import Party
from app.modules.people.public import link_joined_person
from devtools.local_files import LocalFiles
from devtools.local_messages import LocalMailbox
from devtools.local_settings import local_settings

if TYPE_CHECKING:
    from tests.town import Town

BACKEND = Path(__file__).resolve().parents[1]
ADMIN_URL = os.environ.get(
    "HSP_ADMIN_DATABASE_URL", "postgresql://postgres:local-admin@localhost:55432/postgres"
)
PASSWORDS = {role: f"local-{role}" for role in ROLES}


def role_url(role: str, database: str) -> str:
    url = make_url(ADMIN_URL).set(
        drivername="postgresql+psycopg",
        username=role,
        password=PASSWORDS[role],
        database=database,
    )
    return url.render_as_string(hide_password=False)


def migrate(database: str) -> None:
    config = Config(str(BACKEND / "alembic.ini"))
    config.attributes["url"] = role_url("migrator", database)
    command.upgrade(config, "head")


@pytest.fixture(scope="session")
def database_name() -> Iterator[str]:
    """A fresh database for this test process, built the same way as a real one."""
    name = f"hsp_test_{uuid.uuid4().hex[:12]}"
    provision(ADMIN_URL, name, PASSWORDS)
    try:
        migrate(name)
        yield name
    finally:
        with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture(scope="session")
def migrator(database_name: str) -> Iterator[Engine]:
    engine = create_engine(role_url("migrator", database_name))
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def databases(database_name: str) -> Iterator[dict[str, Database]]:
    """One connection pool for each run-time role."""
    pools = {
        role: Database(role_url(role, database_name), process=f"test-{role}", pool_size=10)
        for role in ROLES
        if role != "migrator"
    }
    yield pools
    for pool in pools.values():
        pool.close()


@pytest.fixture
def clean(migrator: Engine) -> None:
    tables = ", ".join(table.fullname for table in Base.metadata.sorted_tables)
    with migrator.begin() as connection:
        connection.exec_driver_sql(f"TRUNCATE {tables}")


@pytest.fixture
def app_db(databases: dict[str, Database], clean: None) -> Database:
    return databases["app"]


@pytest.fixture
def relay_db(databases: dict[str, Database], clean: None) -> Database:
    return databases["relay"]


@pytest.fixture
def platform_db(databases: dict[str, Database], clean: None) -> Database:
    return databases["platform"]


@pytest.fixture
def retention_db(databases: dict[str, Database], clean: None) -> Database:
    return databases["retention"]


@dataclass
class FakeClock:
    current: datetime = datetime(2027, 1, 15, 10, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self.current

    def advance(self, delta: timedelta) -> None:
        self.current += delta


def session_id_of(user_id: uuid.UUID) -> uuid.UUID:
    return uuid.uuid5(user_id, "session")


@dataclass
class FakeAccess:
    """Stands in for identity and access. A token is the user's id."""

    memberships: set[tuple[uuid.UUID, uuid.UUID]] = field(default_factory=set)
    denied: set[str] = field(default_factory=set)
    signed_out: set[uuid.UUID] = field(default_factory=set)

    def authenticate(self, access_token: str) -> Principal | None:
        try:
            user_id = uuid.UUID(access_token)
        except ValueError:
            return None
        return Principal(user_id, session_id_of(user_id))

    def is_session_active(self, session: Session, principal: Principal) -> bool:
        return principal.user_id not in self.signed_out

    def has_active_membership(
        self, session: Session, user_id: uuid.UUID, society_id: uuid.UUID
    ) -> bool:
        return (user_id, society_id) in self.memberships

    def refusal(
        self, session: Session, context: SocietyContext, permission: str, target: Scope | None
    ) -> DomainError | None:
        return PermissionDenied() if permission in self.denied else None


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def access() -> FakeAccess:
    return FakeAccess()


@dataclass
class KnownBreaches:
    passwords: set[str] = field(default_factory=set)

    def contains(self, password: str) -> bool:
        return password in self.passwords


@pytest.fixture
def mailbox() -> LocalMailbox:
    return LocalMailbox()


@pytest.fixture
def breaches() -> KnownBreaches:
    return KnownBreaches()


@pytest.fixture
def identity(
    databases: dict[str, Database],
    clean: None,
    clock: FakeClock,
    mailbox: LocalMailbox,
    breaches: KnownBreaches,
) -> IdentityHttp:
    return build_identity(
        local_settings("ci", "", ""), databases["identity"], clock, mailbox.providers(), breaches
    )


@pytest.fixture
def access_http(clock: FakeClock) -> AccessHttp:
    return AccessHttp(
        build_access(clock), build_vault(local_settings("ci", "", "")), link_joined_person
    )


def add_member(
    database: Database, society_id: uuid.UUID, user_id: uuid.UUID, *roles: str
) -> uuid.UUID:
    """Skips the invitation and the appointment. Returns the id of the membership."""
    now, membership_id = FakeClock().now(), uuid.uuid7()
    with database.society_transaction(context_for(society_id), FakeAccess()) as uow:
        uow.session.add(
            SocietyMembership(
                id=membership_id,
                society_id=society_id,
                user_account_id=user_id,
                display_name="Somebody",
                started_at=now,
            )
        )
        uow.session.flush()
        offices = [role for role in roles if role in OFFICES]
        if offices:
            for row in office_rows(society_id, membership_id, offices):
                uow.session.add(row)
                uow.session.flush()
        for role in set(roles) - set(offices):
            uow.session.add(
                RoleAssignment(
                    id=uuid.uuid7(),
                    society_id=society_id,
                    membership_id=membership_id,
                    role=role,
                    status="active",
                    reason="test",
                    proposed_at=now,
                )
            )
    return membership_id


DAYS = itertools.count()


def office_rows(
    society_id: uuid.UUID, membership_id: uuid.UUID, offices: Sequence[str]
) -> list[Base]:
    """An entry in the register, a committee of its own, and the offices in it."""
    now, party_id, term_id = FakeClock().now(), uuid.uuid7(), uuid.uuid7()
    edited = {"society_id": society_id, "version": 1, "created_at": now, "updated_at": now}
    # Each on another day, because a society has one committee for each first day.
    starts = date(2000, 1, 1) + timedelta(days=next(DAYS) % 9000)
    return [
        Party(
            id=party_id,
            kind="person",
            display_name="Somebody",
            sort_key="somebody",
            membership_id=membership_id,
            **edited,
        ),
        Term(id=term_id, starts_on=starts, basis="election", **edited),
        *(
            OfficeHolding(
                id=uuid.uuid7(),
                society_id=society_id,
                term_id=term_id,
                party_id=party_id,
                office=office,
                kind="elected",
                status="approved",
                reason="test",
                period=Range(starts, None),
                created_at=now,
            )
            for office in offices
        ),
    ]


def context_for(society_id: uuid.UUID, user_id: uuid.UUID | None = None) -> SocietyContext:
    return SocietyContext(society_id, Actor(user_id), "test-request")


@pytest.fixture
def society_a() -> uuid.UUID:
    return uuid.uuid7()


@pytest.fixture
def society_b() -> uuid.UUID:
    return uuid.uuid7()


@pytest.fixture
def files(tmp_path: Path, clock: FakeClock) -> LocalFiles:
    return LocalFiles(tmp_path / "files", "https://testserver", clock)


@pytest.fixture
def town(
    app_db: Database,
    platform_db: Database,
    relay_db: Database,
    retention_db: Database,
    clock: FakeClock,
    mailbox: LocalMailbox,
    identity: IdentityHttp,
    access_http: AccessHttp,
    files: LocalFiles,
) -> Town:
    # Imported here, because that module needs this one.
    from tests.town import build_town

    return build_town(
        app_db,
        platform_db,
        relay_db,
        retention_db,
        clock,
        mailbox,
        identity,
        access_http,
        files,
    )
