"""Tenant applications, for owners and for the office."""

import uuid
from collections.abc import Sequence
from typing import Annotated, Any

from app.core.database import SocietyUnitOfWork
from app.core.errors import FieldError, Invalid
from app.core.fields import Cursor, Limit
from app.core.http import ClockDep, in_society, problem_responses, society_router
from app.modules.access.public import VaultDep
from app.modules.identity.public import (
    Contact,
    ContactKind,
    ContactVault,
    NotAContact,
    ProtectedContact,
)
from app.modules.property.public import OccupancyKind, Relationship
from app.modules.residency.api.schemas import (
    ApplicantInput,
    ApplicantView,
    ApplicationChange,
    ApplicationInput,
    ApplicationList,
    ApplicationReason,
    ApplicationSummary,
    ApplicationView,
    CheckInput,
    CheckView,
    ConfirmInput,
    MoveInInput,
    NewApplication,
    StepView,
)
from app.modules.residency.application.applications import (
    CONFIRM,
    CREATE,
    DECIDE,
    PROCESS,
    READ,
    READ_OWN,
    Applicant,
    ApplicationDetail,
    Details,
    apply_for_tenant,
    approve_application,
    ask_for_more,
    change_application,
    confirm_for_owner,
    hand_in,
    list_applications,
    list_own_applications,
    read_application,
    record_check,
    record_move_in,
    record_no_show,
    reject_application,
    withdraw_application,
)
from app.modules.residency.infrastructure.tables import Application
from app.modules.society.public import KnownUnit
from app.shared.pagination import DEFAULT_PAGE_SIZE

router = society_router("residency")
CONFLICT = problem_responses(409)


def _details(vault: ContactVault, body: ApplicationInput) -> Details:
    return Details(
        OccupancyKind(body.kind),
        body.starts_on,
        body.ends_on,
        body.agreement,
        body.children_count,
        [_applicant(vault, place, person) for place, person in enumerate(body.people)],
    )


def _applicant(vault: ContactVault, place: int, person: ApplicantInput) -> Applicant:
    contacts: list[ProtectedContact] = []
    for kind, value in ((ContactKind.PHONE, person.phone), (ContactKind.EMAIL, person.email)):
        if not value:
            continue
        try:
            contacts.append(vault.protect(Contact.parse(kind, value)))
        except NotAContact as error:
            field = f"body.people.{place}.{kind}"
            raise Invalid(fields=[FieldError(field, f"{kind}_invalid", str(error))]) from error
    relationship = Relationship.PRIMARY if place == 0 else person.relationship
    return Applicant(person.name, relationship, contacts or None)


def _summary(row: Application, unit: KnownUnit) -> dict[str, Any]:
    return {
        "id": row.id,
        "unit_id": row.unit_id,
        "unit_label": unit.label,
        "tenant": row.people[0]["name"],
        "status": row.status,
        "starts_on": row.starts_on,
        "ends_on": row.ends_on,
        "updated_at": row.updated_at,
    }


def _list(
    rows: Sequence[tuple[Application, KnownUnit]], next_cursor: str | None = None
) -> ApplicationList:
    return ApplicationList(
        items=[ApplicationSummary(**_summary(*row)) for row in rows], next_cursor=next_cursor
    )


def _view(vault: ContactVault, found: ApplicationDetail) -> ApplicationView:
    row = found.row
    return ApplicationView(
        **_summary(row, found.unit),
        version=row.version,
        kind="company" if row.kind == OccupancyKind.COMPANY else "let",
        agreement=row.agreement,
        children_count=row.children_count,
        people=[
            ApplicantView(
                name=person["name"],
                relationship=person["relationship"],
                contact_hints=[
                    vault.hint(one["kind"], one["encrypted"]) for one in person["contacts"]
                ],
            )
            for person in row.people
        ],
        confirmed_at=row.confirmed_at,
        confirmation_document=row.confirmation_document,
        moved_in_on=row.moved_in_on,
        checks=[CheckView.model_validate(check) for check in found.checks],
        steps=[StepView.model_validate(step) for step in found.steps],
    )


@router.get("/tenant-applications", operation_id="listTenantApplications", summary="For the office")
def get_applications(
    uow: Annotated[SocietyUnitOfWork, in_society(READ)],
    include_closed: bool = False,
    limit: Limit = DEFAULT_PAGE_SIZE,
    cursor: Cursor = None,
) -> ApplicationList:
    page = list_applications(uow, only_open=not include_closed, limit=limit, cursor=cursor)
    return _list(page.items, page.next_cursor)


@router.get(
    "/my-tenant-applications",
    operation_id="listMyTenantApplications",
    summary="For the flats that you own",
)
def get_own_applications(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_OWN)], clock: ClockDep
) -> ApplicationList:
    return _list(list_own_applications(uow, clock))


@router.get(
    "/tenant-applications/{application_id}",
    operation_id="getTenantApplication",
    summary="One application, with its checks and history",
)
def get_application(
    uow: Annotated[SocietyUnitOfWork, in_society(READ)],
    vault: VaultDep,
    clock: ClockDep,
    application_id: uuid.UUID,
) -> ApplicationView:
    return _view(vault, read_application(uow, clock, application_id))


@router.post(
    "/units/{unit_id}/tenant-applications",
    status_code=201,
    operation_id="createTenantApplication",
    summary="Ask to let the flat to somebody",
    responses=CONFLICT,
)
def post_application(
    uow: Annotated[SocietyUnitOfWork, in_society(CREATE)],
    vault: VaultDep,
    clock: ClockDep,
    unit_id: uuid.UUID,
    body: NewApplication,
) -> ApplicationView:
    found = apply_for_tenant(uow, clock, unit_id, _details(vault, body), hand_in=body.hand_in)
    return _view(vault, found)


@router.put(
    "/tenant-applications/{application_id}",
    operation_id="updateTenantApplication",
    summary="Change a draft, or answer a question of the office",
    responses=CONFLICT,
)
def put_application(
    uow: Annotated[SocietyUnitOfWork, in_society(CREATE)],
    vault: VaultDep,
    clock: ClockDep,
    application_id: uuid.UUID,
    body: ApplicationChange,
) -> ApplicationView:
    return _view(
        vault, change_application(uow, clock, application_id, body.version, _details(vault, body))
    )


@router.post(
    "/tenant-applications/{application_id}/hand-in",
    operation_id="handInTenantApplication",
    summary="Hand in a draft or an answer",
    responses=CONFLICT,
)
def post_hand_in(
    uow: Annotated[SocietyUnitOfWork, in_society(CREATE)],
    vault: VaultDep,
    clock: ClockDep,
    application_id: uuid.UUID,
) -> ApplicationView:
    return _view(vault, hand_in(uow, clock, application_id))


@router.post(
    "/tenant-applications/{application_id}/confirm",
    operation_id="confirmTenantApplication",
    summary="Agree as the owner",
    responses=CONFLICT,
)
def post_confirm(
    uow: Annotated[SocietyUnitOfWork, in_society(CONFIRM)],
    vault: VaultDep,
    clock: ClockDep,
    application_id: uuid.UUID,
    body: ConfirmInput,
) -> ApplicationView:
    return _view(vault, confirm_for_owner(uow, clock, application_id, body.document))


@router.post(
    "/tenant-applications/{application_id}/withdraw",
    operation_id="withdrawTenantApplication",
    summary="Take it back before the decision",
    responses=CONFLICT,
)
def post_withdraw(
    uow: Annotated[SocietyUnitOfWork, in_society(CREATE)],
    vault: VaultDep,
    clock: ClockDep,
    application_id: uuid.UUID,
    body: ApplicationReason,
) -> ApplicationView:
    return _view(vault, withdraw_application(uow, clock, application_id, body.reason))


@router.post(
    "/tenant-applications/{application_id}/ask",
    operation_id="askTenantApplication",
    summary="Ask the owner for something",
    responses=CONFLICT,
)
def post_ask(
    uow: Annotated[SocietyUnitOfWork, in_society(PROCESS)],
    vault: VaultDep,
    clock: ClockDep,
    application_id: uuid.UUID,
    body: ApplicationReason,
) -> ApplicationView:
    return _view(vault, ask_for_more(uow, clock, application_id, body.reason))


@router.post(
    "/tenant-applications/{application_id}/approve",
    operation_id="approveTenantApplication",
    summary="Approve, and enter the tenant in the register",
    responses=CONFLICT,
)
def post_approve(
    uow: Annotated[SocietyUnitOfWork, in_society(DECIDE)],
    vault: VaultDep,
    clock: ClockDep,
    application_id: uuid.UUID,
    body: ApplicationReason,
) -> ApplicationView:
    return _view(vault, approve_application(uow, clock, application_id, body.reason))


@router.post(
    "/tenant-applications/{application_id}/reject",
    operation_id="rejectTenantApplication",
    summary="Refuse",
    responses=CONFLICT,
)
def post_reject(
    uow: Annotated[SocietyUnitOfWork, in_society(DECIDE)],
    vault: VaultDep,
    clock: ClockDep,
    application_id: uuid.UUID,
    body: ApplicationReason,
) -> ApplicationView:
    return _view(vault, reject_application(uow, clock, application_id, body.reason))


@router.post(
    "/tenant-applications/{application_id}/move-in",
    operation_id="recordMoveIn",
    summary="Record that they moved in",
    responses=CONFLICT,
)
def post_move_in(
    uow: Annotated[SocietyUnitOfWork, in_society(PROCESS)],
    vault: VaultDep,
    clock: ClockDep,
    application_id: uuid.UUID,
    body: MoveInInput,
) -> ApplicationView:
    return _view(vault, record_move_in(uow, clock, application_id, body.on, body.note))


@router.post(
    "/tenant-applications/{application_id}/no-show",
    operation_id="recordNoShow",
    summary="Record that nobody moved in",
    responses=CONFLICT,
)
def post_no_show(
    uow: Annotated[SocietyUnitOfWork, in_society(PROCESS)],
    vault: VaultDep,
    clock: ClockDep,
    application_id: uuid.UUID,
    body: ApplicationReason,
) -> ApplicationView:
    return _view(vault, record_no_show(uow, clock, application_id, body.reason))


@router.put(
    "/tenant-applications/{application_id}/checks",
    operation_id="recordTenantCheck",
    summary="Record what the office has checked",
    responses=CONFLICT,
)
def put_check(
    uow: Annotated[SocietyUnitOfWork, in_society(PROCESS)],
    vault: VaultDep,
    clock: ClockDep,
    application_id: uuid.UUID,
    body: CheckInput,
) -> ApplicationView:
    found = record_check(uow, clock, application_id, body.kind, body.state, body.note)
    return _view(vault, found)
