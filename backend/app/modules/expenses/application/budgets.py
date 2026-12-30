"""What the society plans to earn and spend in a year, and how far it has come."""

import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import FieldError
from app.core.records import created, get_row, touch
from app.modules.accounting.public import (
    ZERO,
    AccountType,
    Books,
    EntryType,
    SecondPersonNeeded,
    Treatment,
    balances,
    years_of,
)
from app.modules.expenses.application.common import (
    APPROVE_BUDGET,
    PREPARE_BUDGET,
    READ_PAYMENTS,
    NotOpen,
    account_for,
    audit,
    refuse,
    refuse_if,
)
from app.modules.expenses.domain.figures import BillLine
from app.modules.expenses.infrastructure.tables import Budget, VendorInvoice
from app.modules.identity.public import require_recent_second_factor

# Account and fund.
type Place = tuple[uuid.UUID, uuid.UUID]


@dataclass(frozen=True)
class BudgetLine:
    account_id: uuid.UUID | None
    fund_id: uuid.UUID
    amount: Decimal


def read_lines(row: VendorInvoice) -> list[BillLine]:
    return [
        BillLine(
            uuid.UUID(one["account_id"]),
            uuid.UUID(one["fund_id"]),
            Decimal(one["amount"]),
            Decimal(one["gst_rate"]),
            one["claim_gst"],
            one["description"],
            uuid.UUID(one["cost_centre_id"]) if one["cost_centre_id"] else None,
        )
        for one in row.lines
    ]


def costs(lines: Iterable[BillLine], sign: int = 1) -> dict[Place, Decimal]:
    found: dict[Place, Decimal] = defaultdict(lambda: ZERO)
    for one in lines:
        found[one.account_id, one.fund_id] += sign * one.cost
    return found


def year_with(uow: SocietyUnitOfWork, day: date) -> uuid.UUID | None:
    return next((one.id for one in years_of(uow) if one.starts_on <= day <= one.ends_on), None)


def _bills_of(
    uow: SocietyUnitOfWork, start: date, end: date, without: uuid.UUID | None = None
) -> tuple[dict[Place, Decimal], dict[Place, Decimal]]:
    """What bills of the year cost: those in the books, and those that wait for approval."""
    posted: dict[Place, Decimal] = defaultdict(lambda: ZERO)
    waiting: dict[Place, Decimal] = defaultdict(lambda: ZERO)
    for row in uow.session.scalars(
        select(VendorInvoice).where(
            VendorInvoice.society_id == uow.society_id,
            VendorInvoice.status.in_(("posted", "submitted", "seconding")),
        )
    ):
        if row.id == without or not start <= (row.entered_on or row.invoice_date) <= end:
            continue
        into = posted if row.status == "posted" else waiting
        for place, amount in costs(read_lines(row), -1 if row.kind == "credit_note" else 1).items():
            into[place] += amount
    return posted, waiting


@dataclass(frozen=True)
class Spent:
    planned: Decimal
    actual: Decimal
    waiting: Decimal

    @property
    def left(self) -> Decimal:
        return self.planned - self.actual - self.waiting


def _approved(uow: SocietyUnitOfWork, year_id: uuid.UUID) -> Budget | None:
    return uow.session.scalar(
        select(Budget).where(
            Budget.society_id == uow.society_id,
            Budget.year_id == year_id,
            Budget.status == "approved",
        )
    )


def _planned(row: Budget | None) -> dict[Place, Decimal]:
    return {
        (uuid.UUID(one["account_id"]), uuid.UUID(one["fund_id"])): Decimal(one["amount"])
        for one in (row.lines if row else ())
    }


def _compare(
    uow: SocietyUnitOfWork,
    books: Books,
    year_id: uuid.UUID,
    planned: Mapping[Place, Decimal],
    without: uuid.UUID | None = None,
) -> dict[Place, Spent]:
    year = next(one for one in years_of(uow) if one.id == year_id)
    posted, waiting = _bills_of(uow, year.starts_on, year.ends_on, without)
    actual: dict[Place, Decimal] = {}
    for (account_id, fund_id), moved in balances(
        uow, year_id=year_id, without=(EntryType.CLOSING, EntryType.OPENING)
    ).items():
        kind = books.accounts[account_id].type
        if kind == AccountType.EXPENSE:
            actual[account_id, fund_id] = moved.net
        elif kind == AccountType.INCOME:
            actual[account_id, fund_id] = -moved.net
    # The balance of a direct fund also receives money, so what was spent comes from the bills.
    for place, amount in posted.items():
        if place[0] in books.fund_of_balance:
            actual[place] = amount
    places = planned.keys() | {place for place, amount in actual.items() if amount}
    return {
        place: Spent(planned.get(place, ZERO), actual.get(place, ZERO), waiting.get(place, ZERO))
        for place in places | {p for p in waiting if books.accounts[p[0]].type != "asset"}
    }


def over_budget(
    uow: SocietyUnitOfWork,
    books: Books,
    day: date,
    lines: Sequence[BillLine],
    without: uuid.UUID | None,
) -> list[tuple[str, Decimal]]:
    """The accounts for which these lines are too much, and by how much. Nothing without a
    budget."""
    year_id = year_with(uow, day)
    row = _approved(uow, year_id) if year_id else None
    if row is None or year_id is None:
        return []
    planned = _planned(row)
    now = _compare(uow, books, year_id, planned, without)
    found = []
    for place, amount in costs(lines).items():
        account = books.accounts[place[0]]
        if account.type == AccountType.ASSET and place not in planned:
            continue
        left = now[place].left if place in now else ZERO
        if amount > left:
            found.append((account.name, amount - max(left, ZERO)))
    return found


# Reading


@dataclass(frozen=True)
class BudgetRow:
    account_id: uuid.UUID
    fund_id: uuid.UUID
    code: str
    name: str
    fund: str
    income: bool
    spent: Spent


@dataclass(frozen=True)
class BudgetShown:
    year_id: uuid.UUID
    approved: Budget | None
    # A draft, or what waits for a decision.
    open: Budget | None
    rows: Sequence[BudgetRow]


def read_budget(uow: SocietyUnitOfWork, year_id: uuid.UUID) -> BudgetShown:
    uow.authorise(READ_PAYMENTS)
    books = Books(uow)
    if all(one.id != year_id for one in years_of(uow)):
        raise refuse("query.year_id", "unknown_year", "Choose a financial year")
    approved = _approved(uow, year_id)
    rows = [
        BudgetRow(
            account_id,
            fund_id,
            books.accounts[account_id].code,
            books.accounts[account_id].name,
            books.funds[fund_id].name,
            books.accounts[account_id].type == AccountType.INCOME,
            spent,
        )
        for (account_id, fund_id), spent in _compare(
            uow, books, year_id, _planned(approved)
        ).items()
    ]
    rows.sort(key=lambda one: (not one.income, one.code, one.fund))
    return BudgetShown(year_id, approved, _open(uow, year_id), rows)


def _open(uow: SocietyUnitOfWork, year_id: uuid.UUID) -> Budget | None:
    return uow.session.scalar(
        select(Budget).where(
            Budget.society_id == uow.society_id,
            Budget.year_id == year_id,
            Budget.status.in_(("draft", "submitted")),
        )
    )


# Preparing and deciding


def save_budget(
    uow: SocietyUnitOfWork,
    clock: Clock,
    year_id: uuid.UUID,
    lines: Sequence[BudgetLine],
    decision: str | None,
    based_on: int,
) -> Budget:
    """`based_on` is 0 for a new draft. It replaces the approved one only when it is approved."""
    uow.authorise(PREPARE_BUDGET)
    uow.lock("expenses-budget")
    books = Books(uow)
    problems = []
    if all(one.id != year_id for one in years_of(uow)):
        problems.append(FieldError("body.year_id", "unknown_year", "Choose a financial year"))
    stored, seen = [], set()
    for number, line in enumerate(lines):
        account_id = account_for(books, line.account_id, line.fund_id)
        account = books.accounts.get(account_id) if account_id else None
        fund = books.funds.get(line.fund_id)
        at = f"body.lines.{number}"
        if fund is None:
            problems.append(FieldError(f"{at}.fund_id", "unknown_fund", "Choose a fund"))
        direct = fund is not None and fund.treatment == Treatment.DIRECT
        if (
            account is None
            or account.heading
            or not (account.type in (AccountType.INCOME, AccountType.EXPENSE) or direct)
        ):
            problems.append(FieldError(f"{at}.account_id", "unknown_account", "Choose an account"))
        elif (account.id, line.fund_id) in seen:
            problems.append(FieldError(f"{at}.account_id", "repeated", "Enter each once"))
        if account is not None:
            seen.add((account.id, line.fund_id))
        stored.append(
            {
                "account_id": str(account_id),
                "fund_id": str(line.fund_id),
                "amount": f"{line.amount:.2f}",
            }
        )
    refuse_if(problems)
    row = _open(uow, year_id)
    if row is None:
        if based_on:
            raise NotOpen
        row = Budget(
            **created(uow, clock), year_id=year_id, lines=stored, decision=decision, status="draft"
        )
        uow.session.add(row)
    else:
        row = get_row(uow, Budget, row.id, lock=True)
        if row.status != "draft":
            raise NotOpen
        touch(uow, clock, row, based_on)
        row.lines, row.decision = stored, decision
    uow.session.flush()
    _audit(uow, clock, "saved", row)
    return row


def submit_budget(uow: SocietyUnitOfWork, clock: Clock, budget_id: uuid.UUID) -> Budget:
    uow.authorise(PREPARE_BUDGET)
    row = _locked(uow, budget_id, "draft")
    problems = []
    if not row.lines:
        problems.append(FieldError("body.lines", "nothing_planned", "Enter at least one amount"))
    if not row.decision:
        problems.append(FieldError("body.decision", "resolution_needed", "Name the decision"))
    refuse_if(problems)
    row.status = "submitted"
    row.submitted_at, row.submitted_by = clock.now(), uow.context.actor.user_id
    row.decided_at = row.decided_by = row.decision_reason = None
    uow.session.flush()
    _audit(uow, clock, "submitted", row)
    return row


def withdraw_budget(uow: SocietyUnitOfWork, clock: Clock, budget_id: uuid.UUID) -> Budget:
    """Back to a draft, or a draft dropped."""
    uow.authorise(PREPARE_BUDGET)
    row = _locked(uow, budget_id, "draft", "submitted")
    row.status = "withdrawn" if row.status == "draft" else "draft"
    uow.session.flush()
    _audit(uow, clock, "withdrawn", row)
    return row


def decide_budget(
    uow: SocietyUnitOfWork, clock: Clock, budget_id: uuid.UUID, *, approve: bool, reason: str | None
) -> Budget:
    uow.authorise(APPROVE_BUDGET)
    if approve:
        require_recent_second_factor(uow, clock)
    uow.lock("expenses-budget")
    row = _locked(uow, budget_id, "submitted")
    if uow.context.actor.user_id in (row.submitted_by, row.created_by):
        raise SecondPersonNeeded
    if approve:
        before = _approved(uow, row.year_id)
        if before is not None:
            before.status = "replaced"
            uow.session.flush()
    row.status = "approved" if approve else "draft"
    row.decided_at, row.decided_by = clock.now(), uow.context.actor.user_id
    row.decision_reason = reason
    uow.session.flush()
    _audit(uow, clock, "approved" if approve else "rejected", row, reason)
    return row


def _locked(uow: SocietyUnitOfWork, budget_id: uuid.UUID, *statuses: str) -> Budget:
    row = get_row(uow, Budget, budget_id, lock=True)
    if row.status not in statuses:
        raise NotOpen
    return row


def _audit(
    uow: SocietyUnitOfWork, clock: Clock, what: str, row: Budget, reason: str | None = None
) -> None:
    values: dict[str, str | Decimal | date | bool | None] = {
        "lines": str(len(row.lines)),
        "decision": row.decision,
    }
    audit(uow, clock, f"budget.{what}", "budget", row.id, values, reason)
