"""A few invented maintenance contracts for one local society."""

import uuid
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select

from app.core.clock import Clock
from app.core.context import Actor, SocietyContext
from app.core.database import Database
from app.entrypoints.composition import build_access
from app.modules.assets.application.contracts import ContractDetails, add_contract, renew_contract
from app.modules.assets.domain.contracts import ContractKind
from app.modules.assets.infrastructure.tables import MaintenanceContract
from app.shared.dates import india_date

# Kind, what it covers, company, days until the last day, amount.
CONTRACTS = (
    (ContractKind.LIFT, "Both lifts of Tower A", "Example Lift Service", 18, 64000),
    (ContractKind.FIRE_SAFETY, "24 fire extinguishers", "Example Fire Care", -6, 18500),
    (ContractKind.WATER_TANK, "Overhead and underground tanks", "Example Tank Care", 96, 12000),
    (ContractKind.PEST_CONTROL, "Stairs, ducts and the garden", "Example Pest Care", 204, 21600),
)  # fmt: skip


def keep_example_contracts(
    society_side: Database, clock: Clock, society_id: uuid.UUID, keeper: uuid.UUID
) -> None:
    """Does nothing if there are contracts already."""
    today, year = india_date(clock.now()), timedelta(days=364)
    context = SocietyContext(society_id, Actor(keeper), "local-seed")
    with society_side.society_transaction(context, build_access(clock)) as uow:
        if uow.session.scalar(select(MaintenanceContract.id).limit(1)):
            return

        def term(
            kind: ContractKind, covers: str, company: str, left: int, amount: int
        ) -> ContractDetails:
            last = today + timedelta(days=left)
            return ContractDetails(
                kind, covers, last - year, last, company=company, amount=Decimal(amount)
            )

        for one in CONTRACTS:
            add_contract(uow, clock, term(*one))
        cameras = (ContractKind.CCTV, "Cameras at the gate and in the parking", "Example Cameras")
        before = add_contract(uow, clock, term(*cameras, -40, 9000))
        renew_contract(uow, clock, before.contract.id, term(*cameras, 325, 9600))
