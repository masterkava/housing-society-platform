"""Maintenance contracts, for the office and the committee."""

import uuid
from typing import Annotated

from fastapi import Depends, Query

from app.core.database import SocietyUnitOfWork
from app.core.fields import Cursor, Limit
from app.core.http import (
    ClockDep,
    IdempotentCommand,
    in_society,
    problem_responses,
    society_router,
)
from app.modules.assets.api.schemas import (
    ContractClose,
    ContractInput,
    ContractLink,
    ContractList,
    ContractUpdate,
    ContractVendor,
    ContractVendors,
    ContractView,
)
from app.modules.assets.application import contracts
from app.modules.assets.application.contracts import MANAGE, READ, ContractDetails, ContractShown
from app.modules.documents.public import FilesDep, link_to

router = society_router("assets")
CONFLICT = problem_responses(409)

Reads = Annotated[SocietyUnitOfWork, in_society(READ)]
Manages = Annotated[SocietyUnitOfWork, in_society(MANAGE)]
Once = Annotated[IdempotentCommand, Depends()]


def _view(shown: ContractShown) -> ContractView:
    computed = {"company_name", "state", "remind_on", "file_name", "renewed_by"}
    row = shown.contract
    return ContractView(
        **{name: getattr(row, name) for name in ContractView.model_fields.keys() - computed},
        company_name=shown.company_name,
        state=shown.state,
        remind_on=shown.remind_on,
        file_name=shown.file.file_name if shown.file else None,
        renewed_by=shown.renewed_by,
    )


def _details(body: ContractInput) -> ContractDetails:
    return ContractDetails(**body.model_dump(exclude={"version"}))


@router.get(
    "/maintenance-contracts",
    operation_id="listMaintenanceContracts",
    summary="Current ones with the next to end first, or those of the past",
)
def get_contracts(
    uow: Reads,
    clock: ClockDep,
    show: Annotated[contracts.ContractShow, Query()] = "current",
    cursor: Cursor = None,
    limit: Limit = 50,
) -> ContractList:
    page = contracts.list_contracts(uow, clock, show=show, limit=limit, cursor=cursor)
    return ContractList(items=[_view(one) for one in page.items], next_cursor=page.next_cursor)


@router.get(
    "/maintenance-contract-vendors",
    operation_id="listMaintenanceContractVendors",
    summary="Vendors with whom a contract can be made",
)
def get_vendors(uow: Manages) -> ContractVendors:
    return ContractVendors(
        items=[ContractVendor(id=one.id, name=one.name) for one in contracts.vendor_choices(uow)]
    )


@router.post(
    "/maintenance-contracts",
    status_code=201,
    operation_id="createMaintenanceContract",
    summary="Write down a contract. People are reminded 30 days before it ends",
    responses=CONFLICT,
)
def post_contract(
    uow: Manages, clock: ClockDep, command: Once, body: ContractInput
) -> ContractView:
    return command.run(
        uow,
        MANAGE,
        body,
        ContractView,
        lambda: _view(contracts.add_contract(uow, clock, _details(body))),
    )


@router.get(
    "/maintenance-contracts/{contract_id}",
    operation_id="getMaintenanceContract",
    summary="One contract",
)
def get_contract(uow: Reads, clock: ClockDep, contract_id: uuid.UUID) -> ContractView:
    return _view(contracts.read_contract(uow, clock, contract_id))


@router.put(
    "/maintenance-contracts/{contract_id}",
    operation_id="updateMaintenanceContract",
    summary="Correct a contract",
    responses=CONFLICT,
)
def put_contract(
    uow: Manages, clock: ClockDep, contract_id: uuid.UUID, body: ContractUpdate
) -> ContractView:
    return _view(contracts.change_contract(uow, clock, contract_id, body.version, _details(body)))


@router.post(
    "/maintenance-contracts/{contract_id}/renew",
    status_code=201,
    operation_id="renewMaintenanceContract",
    summary="Add the next term. The one before it stays as it was",
    responses=CONFLICT,
)
def post_renewal(
    uow: Manages, clock: ClockDep, command: Once, contract_id: uuid.UUID, body: ContractInput
) -> ContractView:
    return command.run(
        uow,
        MANAGE,
        body,
        ContractView,
        lambda: _view(contracts.renew_contract(uow, clock, contract_id, _details(body))),
    )


@router.post(
    "/maintenance-contracts/{contract_id}/close",
    operation_id="closeMaintenanceContract",
    summary="It is not renewed, was ended early, or was entered by mistake",
    responses=CONFLICT,
)
def post_close(
    uow: Manages, clock: ClockDep, contract_id: uuid.UUID, body: ContractClose
) -> ContractView:
    return _view(contracts.close_contract(uow, clock, contract_id, body.reason))


@router.post(
    "/maintenance-contracts/{contract_id}/link",
    operation_id="createMaintenanceContractLink",
    summary="An address that opens the signed contract for some minutes",
)
def post_link(uow: Reads, clock: ClockDep, files: FilesDep, contract_id: uuid.UUID) -> ContractLink:
    link = link_to(files, clock, contracts.file_of(uow, contract_id))
    return ContractLink(url=link.url, expires_at=link.expires_at)
