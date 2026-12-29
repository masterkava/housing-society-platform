from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.dependencies.models import Dependant

from app.core.clock import Clock
from app.core.database import Database
from app.core.errors import PermissionDenied, Unauthenticated
from app.core.http import (
    BearerCredentials,
    StrictRoute,
    all_dependants,
    problem_responses,
)
from app.core.logging import add_to_log_context
from app.modules.identity.public import ContactVault
from app.modules.platform.application.staff_access import StaffUnitOfWork, find_staff
from app.modules.platform.application.staff_tokens import StaffTokens


@dataclass(frozen=True)
class PlatformServices:
    """`database` is connected as the `platform` role, which cannot read any society's data."""

    database: Database
    tokens: StaffTokens
    vault: ContactVault
    clock: Clock


class NotStaff(PermissionDenied):
    code = "platform.not_staff"
    title = "You are signed in, but you have no access to this console"


def get_platform(request: Request) -> PlatformServices:
    services: PlatformServices = request.app.state.platform
    return services


PlatformDep = Annotated[PlatformServices, Depends(get_platform)]


class StaffTransaction:
    """Checks the token and the staff list, and opens a transaction for the use case.

    `permission` is what the use case must check, as in a society. None is for the one operation
    that only tells people who they are.
    """

    def __init__(self, permission: str | None) -> None:
        self.permission = permission

    def __call__(
        self, request: Request, credentials: BearerCredentials, services: PlatformDep
    ) -> Iterator[StaffUnitOfWork]:
        subject = services.tokens.read_subject(credentials.credentials) if credentials else None
        if subject is None:
            raise Unauthenticated
        with services.database.transaction() as session:
            member = find_staff(session, subject)
            if member is None:
                raise NotStaff
            add_to_log_context(staff_id=member.id)
            uow = StaffUnitOfWork(session, member.id, member.role, request.state.request_id)
            yield uow
            if self.permission is not None:
                uow.require_checked(self.permission)


def as_staff(permission: str | None) -> Any:
    return Depends(StaffTransaction(permission), scope="function")


def staff_permission(dependant: Dependant) -> str | None:
    """The permission an operation declares through `as_staff`, or None."""
    for child in all_dependants(dependant):
        if isinstance(child.call, StaffTransaction):
            return child.call.permission
    return None


def platform_router(tag: str) -> APIRouter:
    return APIRouter(
        prefix="/platform/v1",
        tags=[tag],
        route_class=StrictRoute,
        responses=problem_responses(400, 401, 403, 404, 409, 422, 500, 503),
    )
