import enum
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from sqlalchemy import MetaData, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session

from app.core.access import AccessPolicy, Scope
from app.core.context import PlatformContext, SocietyContext


class DataClass(enum.StrEnum):
    """MULTI_TENANCY.md section 2. Every table has exactly one."""

    PLATFORM = "platform"
    PLATFORM_ABOUT_SOCIETY = "platform_about_society"
    USER = "user"
    SOCIETY = "society"
    BRIDGE = "bridge"


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


def data_class(value: DataClass) -> dict[str, DataClass]:
    """Registers a table's data class: `__table_args__ = (..., {"info": data_class(...)})`."""
    return {"data_class": value}


class UnsafeDatabaseRole(RuntimeError):
    pass


class SocietyAlreadySet(RuntimeError):
    pass


class PermissionNotChecked(RuntimeError):
    pass


@dataclass
class SocietyUnitOfWork:
    """One transaction inside one verified society. Repositories and use cases require it."""

    session: Session
    context: SocietyContext
    access: AccessPolicy
    _checked: set[str] = field(default_factory=set)

    @property
    def society_id(self) -> uuid.UUID:
        return self.context.society_id

    def authorise(self, permission: str, target: Scope | None = None) -> None:
        """Every use case calls this first. System work has no user whose rights to check."""
        if not self.context.actor.is_system:
            refusal = self.access.refusal(self.session, self.context, permission, target)
            if refusal is not None:
                raise refusal
        self._checked.add(permission)

    def may(self, permission: str, target: Scope | None = None) -> bool:
        """For leaving something out of an answer. It does not replace `authorise`."""
        if self.context.actor.is_system:
            return True
        return self.access.refusal(self.session, self.context, permission, target) is None

    def lock(self, name: str) -> None:
        """Makes others in this society with the same name wait until this transaction ends."""
        self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:name, 0))"),
            {"name": f"{self.society_id}:{name}"},
        )

    def require_checked(self, permission: str) -> None:
        if permission not in self._checked:
            raise PermissionNotChecked(permission)


@dataclass
class PlatformUnitOfWork:
    session: Session
    context: PlatformContext


@dataclass
class UserUnitOfWork:
    """One transaction of a signed-in person who has not chosen a society."""

    session: Session
    user_id: uuid.UUID
    session_id: uuid.UUID
    request_id: str
    access: AccessPolicy


def enter_user(session: Session, user_id: uuid.UUID) -> None:
    session.execute(text("SELECT set_config('app.user_id', :value, true)"), {"value": str(user_id)})


def enter_society(
    session: Session, context: SocietyContext, access: AccessPolicy
) -> SocietyUnitOfWork:
    """Sets the society for the rest of this transaction. The setting ends with the transaction."""
    current = session.scalar(text("SELECT core.current_society_id()"))
    if current is not None and current != context.society_id:
        raise SocietyAlreadySet("A transaction cannot move from one society to another")
    session.execute(
        text("SELECT set_config('app.society_id', :value, true)"),
        {"value": str(context.society_id)},
    )
    if context.actor.user_id is not None:
        enter_user(session, context.actor.user_id)
    return SocietyUnitOfWork(session=session, context=context, access=access)


class Database:
    def __init__(
        self, url: str, *, process: str, pool_size: int = 5, pool_timeout: float = 5.0
    ) -> None:
        self.engine = create_engine(
            url,
            pool_size=pool_size,
            max_overflow=0,
            pool_timeout=pool_timeout,
            pool_pre_ping=True,
            # Statement parameters can hold personal data and would otherwise appear in errors.
            hide_parameters=True,
            connect_args={"application_name": f"hsp-{process}", "connect_timeout": 5},
        )

    @contextmanager
    def transaction(self) -> Iterator[Session]:
        with Session(self.engine, expire_on_commit=False) as session, session.begin():
            yield session

    @contextmanager
    def society_transaction(
        self, context: SocietyContext, access: AccessPolicy
    ) -> Iterator[SocietyUnitOfWork]:
        with self.transaction() as session:
            yield enter_society(session, context, access)

    def require_role(self, expected: str) -> None:
        """Refuses to start a process that was given the wrong or an over-powerful credential."""
        with self.engine.connect() as connection:
            role = connection.execute(
                text(
                    "SELECT rolname, rolsuper OR rolbypassrls AS bypasses"
                    " FROM pg_roles WHERE rolname = current_user"
                )
            ).one()
        if role.rolname != expected or role.bypasses:
            raise UnsafeDatabaseRole(
                f"Expected the restricted role '{expected}', got '{role.rolname}'"
            )

    def ping(self) -> None:
        with self.engine.connect() as connection:
            connection.execute(text("SELECT 1"))

    def close(self) -> None:
        self.engine.dispose()
