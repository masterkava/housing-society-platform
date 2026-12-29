import uuid
from datetime import datetime
from typing import Annotated

from fastapi import Header, Query
from pydantic import Field, StringConstraints

from app.core.errors import FieldError, Invalid
from app.core.http import ApiModel
from app.modules.identity.public import Contact, ContactKind, NotAContact
from app.modules.platform.api.dependencies import PlatformDep, as_staff, platform_router
from app.modules.platform.application.activity import list_activity
from app.modules.platform.application.societies import (
    NewSociety,
    change_status,
    invite_administrator,
    list_societies,
    read_society,
    register_society,
)
from app.modules.platform.application.staff_access import StaffUnitOfWork
from app.modules.platform.domain.societies import OrganisationType, SocietyStatus
from app.modules.platform.domain.staff import (
    CREATE_SOCIETY,
    MANAGE_SOCIETY,
    READ_AUDIT,
    READ_SOCIETIES,
    STAFF_ROLES,
)
from app.modules.platform.infrastructure.tables import StaffMember
from app.shared.pagination import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE

router = platform_router("platform")

Text200 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]


class StaffView(ApiModel):
    display_name: str
    permissions: list[str]


class AdministratorInput(ApiModel):
    display_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)
    ] = Field(repr=False)
    contact_kind: ContactKind
    contact: str = Field(max_length=254, repr=False)

    def parsed(self) -> Contact:
        try:
            return Contact.parse(self.contact_kind, self.contact)
        except NotAContact as error:
            raise Invalid(
                fields=[FieldError("body.contact", f"{self.contact_kind}_invalid", str(error))]
            ) from error


class NewSocietyInput(ApiModel):
    name: Text200
    organisation_type: OrganisationType
    state_code: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]


class StatusReason(ApiModel):
    reason: Text200


class SocietyView(ApiModel):
    society_id: uuid.UUID
    name: str
    organisation_type: OrganisationType
    state_code: str
    status: SocietyStatus
    administrator_name: str | None = Field(
        repr=False, description="The person who was invited to set the society up"
    )
    created_at: datetime
    activated_at: datetime | None


class SocietyPage(ApiModel):
    items: list[SocietyView]
    next_cursor: str | None


class ActivityChange(ApiModel):
    old: str | None
    new: str | None


class ActivityView(ApiModel):
    id: uuid.UUID
    occurred_at: datetime
    staff_name: str
    action: str
    object_id: uuid.UUID
    society_name: str | None
    reason: str | None
    changes: dict[str, ActivityChange]


class ActivityPage(ApiModel):
    items: list[ActivityView]
    next_cursor: str | None


@router.get("/me", operation_id="getStaffMember", summary="Who you are and what you may do")
def get_me(uow: Annotated[StaffUnitOfWork, as_staff(None)]) -> StaffView:
    member = uow.session.get_one(StaffMember, uow.staff_id)
    return StaffView(display_name=member.display_name, permissions=sorted(STAFF_ROLES[member.role]))


@router.get("/societies", operation_id="listSocieties", summary="List societies, newest first")
def get_societies(
    uow: Annotated[StaffUnitOfWork, as_staff(READ_SOCIETIES)],
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    cursor: Annotated[str | None, Query(max_length=100)] = None,
) -> SocietyPage:
    page = list_societies(uow, limit=limit, cursor=cursor)
    return SocietyPage(
        items=[SocietyView.model_validate(row) for row in page.items],
        next_cursor=page.next_cursor,
    )


@router.post(
    "/societies", status_code=201, operation_id="registerSociety", summary="Register a society"
)
def post_society(
    uow: Annotated[StaffUnitOfWork, as_staff(CREATE_SOCIETY)],
    services: PlatformDep,
    body: NewSocietyInput,
    idempotency_key: Annotated[
        str, Header(min_length=8, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    ],
) -> SocietyView:
    new = NewSociety(body.name, body.organisation_type, body.state_code)
    return SocietyView.model_validate(register_society(uow, services.clock, new, idempotency_key))


@router.get("/societies/{society_id}", operation_id="getSociety", summary="One society")
def get_society(
    uow: Annotated[StaffUnitOfWork, as_staff(READ_SOCIETIES)], society_id: uuid.UUID
) -> SocietyView:
    return SocietyView.model_validate(read_society(uow, society_id))


@router.post(
    "/societies/{society_id}/invite-administrator",
    operation_id="inviteAdministrator",
    summary="Invite the first administrator, or correct an earlier invitation",
)
def post_invite_administrator(
    uow: Annotated[StaffUnitOfWork, as_staff(CREATE_SOCIETY)],
    services: PlatformDep,
    society_id: uuid.UUID,
    body: AdministratorInput,
) -> SocietyView:
    contact = services.vault.protect(body.parsed())
    return SocietyView.model_validate(
        invite_administrator(uow, services.clock, society_id, body.display_name, contact)
    )


@router.post(
    "/societies/{society_id}/activate",
    operation_id="activateSociety",
    summary="Start a society, or end its suspension",
)
def post_activate(
    uow: Annotated[StaffUnitOfWork, as_staff(MANAGE_SOCIETY)],
    services: PlatformDep,
    society_id: uuid.UUID,
    body: StatusReason,
) -> SocietyView:
    return SocietyView.model_validate(
        change_status(uow, services.clock, society_id, SocietyStatus.ACTIVE, body.reason)
    )


@router.post(
    "/societies/{society_id}/suspend",
    operation_id="suspendSociety",
    summary="Limit a society to what must always work",
)
def post_suspend(
    uow: Annotated[StaffUnitOfWork, as_staff(MANAGE_SOCIETY)],
    services: PlatformDep,
    society_id: uuid.UUID,
    body: StatusReason,
) -> SocietyView:
    return SocietyView.model_validate(
        change_status(uow, services.clock, society_id, SocietyStatus.SUSPENDED, body.reason)
    )


@router.get("/activity", operation_id="listActivity", summary="What our own staff did")
def get_activity(
    uow: Annotated[StaffUnitOfWork, as_staff(READ_AUDIT)],
    society_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    cursor: Annotated[str | None, Query(max_length=100)] = None,
) -> ActivityPage:
    page = list_activity(uow, limit=limit, cursor=cursor, society_id=society_id)
    return ActivityPage(
        items=[ActivityView.model_validate(row) for row in page.items],
        next_cursor=page.next_cursor,
    )
