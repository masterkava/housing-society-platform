"""Turns what the use cases return into answers."""

import uuid
from collections.abc import Sequence
from typing import Any, Protocol

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.modules.access.public import names_of
from app.modules.accounting.api.dependencies import AccountingHttp
from app.modules.accounting.api.schemas import (
    AccountView,
    CloseRequestView,
    ExaminedView,
    LineView,
    PeriodView,
    ProblemView,
    VoucherSummary,
    VoucherView,
    YearList,
    YearView,
)
from app.modules.accounting.application.common import Books
from app.modules.accounting.application.periods import YearsShown
from app.modules.accounting.application.vouchers import Examined, VoucherShown
from app.modules.accounting.domain.ledger import ZERO, Line
from app.modules.accounting.infrastructure.tables import Account, FinancialYear, Voucher


def account_view(books: Books, row: Account) -> AccountView:
    fund = books.fund_of_balance.get(row.id)
    return AccountView(
        fund_id=fund.id if fund else None,
        **{name: getattr(row, name) for name in AccountView.model_fields if name != "fund_id"},
    )


def year_list(uow: SocietyUnitOfWork, found: YearsShown) -> YearList:
    names = names_of(
        uow, {one for row in found.requests for one in (row.created_by, row.decided_by)}
    )
    me = uow.context.actor.user_id
    return YearList(
        items=[
            YearView(
                id=one.year.id,
                label=one.year.label,
                starts_on=one.year.starts_on,
                ends_on=one.year.ends_on,
                status=one.year.status,
                periods=[PeriodView.model_validate(period) for period in one.periods],
            )
            for one in found.years
        ],
        requests=[
            CloseRequestView(
                id=row.id,
                kind=row.kind,
                period_id=row.period_id,
                year_id=row.year_id,
                status=row.status,
                reason=row.reason,
                requested_by=_name(names, row.created_by),
                requested_by_me=row.created_by == me,
                requested_at=row.created_at,
                decided_by=_name(names, row.decided_by),
                decision_reason=row.decision_reason,
            )
            for row in found.requests
        ],
    )


def _name(names: dict[uuid.UUID, str], user_id: uuid.UUID | None) -> str | None:
    return names.get(user_id) if user_id else None


def line_views(
    uow: SocietyUnitOfWork, http: AccountingHttp, books: Books, lines: Sequence[Line]
) -> list[LineView]:
    names = http.name_all(uow, [line.sub_ledger for line in lines])
    views = []
    for line in lines:
        account, fund = books.accounts.get(line.account_id), books.funds.get(line.fund_id)
        ref = line.sub_ledger
        views.append(
            LineView(
                account_id=line.account_id,
                # A draft may name something that does not exist.
                account_code=account.code if account else "",
                account_name=account.name if account else "",
                fund_id=line.fund_id,
                fund_name=fund.name if fund else "",
                debit=line.debit,
                credit=line.credit,
                sub_ledger_kind=ref.kind if ref else None,
                sub_ledger_id=ref.id if ref else None,
                sub_ledger_name=names.get(ref.id) if ref else None,
                cost_centre_id=line.cost_centre_id,
            )
        )
    return views


def examined_view(
    uow: SocietyUnitOfWork, http: AccountingHttp, books: Books, found: Examined, written: int
) -> ExaminedView:
    return ExaminedView(
        lines=line_views(uow, http, books, found.lines),
        added_lines=len(found.lines) - written,
        debit=found.debit,
        credit=found.credit,
        difference=abs(found.debit - found.credit),
        problems=[ProblemView(field=one.field, code=one.code) for one in found.problems],
    )


def _summary(uow: SocietyUnitOfWork, row: Voucher, names: dict[uuid.UUID, str]) -> dict[str, Any]:
    prepared_by = row.submitted_by or row.created_by
    me = uow.context.actor.user_id
    return {
        "id": row.id,
        "entry_type": row.entry_type,
        "status": row.status,
        "entry_date": row.entry_date,
        "narration": row.narration,
        "total": sum((type(ZERO)(line["debit"]) for line in row.lines), ZERO),
        "prepared_by": _name(names, prepared_by),
        "prepared_by_me": me in (row.submitted_by, row.created_by),
        "updated_at": row.updated_at,
    }


def voucher_summaries(uow: SocietyUnitOfWork, rows: Sequence[Voucher]) -> list[VoucherSummary]:
    names = names_of(uow, {row.submitted_by or row.created_by for row in rows})
    return [VoucherSummary(**_summary(uow, row, names)) for row in rows]


def voucher_view(uow: SocietyUnitOfWork, http: AccountingHttp, shown: VoucherShown) -> VoucherView:
    row, books = shown.voucher, Books(uow)
    names = names_of(uow, {row.submitted_by, row.created_by, row.decided_by})
    lines = shown.details.lines
    return VoucherView(
        **_summary(uow, row, names),
        version=row.version,
        reference=row.reference,
        reason=row.reason,
        lines=line_views(uow, http, books, lines),
        examined=examined_view(uow, http, books, shown.examined, len(lines)),
        submitted_at=row.submitted_at,
        decided_by=_name(names, row.decided_by),
        decided_at=row.decided_at,
        decision_reason=row.decision_reason,
        entry_id=row.entry_id,
        entry_number=shown.entry.number if shown.entry else None,
    )


class _HasYear(Protocol):
    @property
    def year(self) -> FinancialYear: ...


def statement(found: _HasYear, clock: Clock) -> dict[str, Any]:
    return {
        "year": found.year.label,
        "year_closed": found.year.status == "closed",
        "generated_at": clock.now(),
    }
