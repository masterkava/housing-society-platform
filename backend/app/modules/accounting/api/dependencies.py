import uuid
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import select

from app.core.database import SocietyUnitOfWork
from app.modules.accounting.application.common import ClosingNote, LedgerCheck, SubLedgerNames
from app.modules.accounting.application.exports import BookFile
from app.modules.accounting.domain.ledger import SubLedger, SubLedgerKind
from app.modules.accounting.infrastructure.tables import Investment
from app.modules.people.public import known_parties


class PartyNames:
    kind = SubLedgerKind.PARTY

    def __call__(
        self, uow: SocietyUnitOfWork, ids: Collection[uuid.UUID]
    ) -> Mapping[uuid.UUID, str]:
        return {key: party.display_name for key, party in known_parties(uow, ids).items()}


class DepositNames:
    kind = SubLedgerKind.INVESTMENT

    def __call__(
        self, uow: SocietyUnitOfWork, ids: Collection[uuid.UUID]
    ) -> Mapping[uuid.UUID, str]:
        rows = uow.session.execute(
            select(Investment.id, Investment.bank, Investment.reference).where(
                Investment.society_id == uow.society_id, Investment.id.in_(ids)
            )
        )
        return {row.id: f"{row.bank}, {row.reference}" for row in rows}


@dataclass(frozen=True)
class AccountingHttp:
    """What modules above this one add to it."""

    names: Sequence[SubLedgerNames] = ()
    checks: Sequence[LedgerCheck] = ()
    notes: Sequence[ClosingNote] = ()
    files: Sequence[BookFile] = ()

    def name_all(
        self, uow: SocietyUnitOfWork, found: Iterable[SubLedger | None]
    ) -> dict[uuid.UUID, str]:
        wanted = [one for one in found if one]
        names: dict[uuid.UUID, str] = {}
        sources: list[SubLedgerNames] = [PartyNames(), DepositNames(), *self.names]
        for source in sources:
            ids = {one.id for one in wanted if one.kind is source.kind}
            if ids:
                names.update(source(uow, ids))
        return names


def get_accounting(request: Request) -> AccountingHttp:
    accounting: AccountingHttp = request.app.state.accounting
    return accounting


AccountingDep = Annotated[AccountingHttp, Depends(get_accounting)]
