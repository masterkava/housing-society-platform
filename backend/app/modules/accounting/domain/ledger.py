"""What an entry is made of, and the rules that need neither a database nor a clock."""

import enum
import hashlib
import json
import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

ZERO = Decimal("0.00")


class AccountType(enum.StrEnum):
    ASSET = "asset"
    LIABILITY = "liability"
    EQUITY = "equity"
    INCOME = "income"
    EXPENSE = "expense"


# These start every year at nothing. The others carry their balance forward.
OF_ONE_YEAR = frozenset({AccountType.INCOME, AccountType.EXPENSE})
# An increase of these is a debit.
DEBIT_SIDE = frozenset({AccountType.ASSET, AccountType.EXPENSE})


class SubLedgerKind(enum.StrEnum):
    """Whom or what a line on a control account is about."""

    RECEIVABLE_ACCOUNT = "receivable_account"
    PARTY = "party"
    INVESTMENT = "investment"


class MoneyKind(enum.StrEnum):
    CASH = "cash"
    BANK = "bank"


class EntryType(enum.StrEnum):
    ORDINARY = "ordinary"
    OPENING = "opening"
    AUDIT_ADJUSTMENT = "audit_adjustment"
    APPROPRIATION = "appropriation"
    CLOSING = "closing"
    REVERSAL = "reversal"


class Treatment(enum.StrEnum):
    """How money for a fund and spending from it are shown. The auditor decides."""

    # Straight in and out of the fund's own balance.
    DIRECT = "direct"
    # As income and expenses of the fund. The year end carries the difference to its balance.
    THROUGH_STATEMENT = "through_statement"


class PeriodStatus(enum.StrEnum):
    FUTURE = "future"
    OPEN = "open"
    SOFT_CLOSED = "soft_closed"
    CLOSED = "closed"


@dataclass(frozen=True)
class SubLedger:
    kind: SubLedgerKind
    id: uuid.UUID


@dataclass(frozen=True)
class Line:
    """Either a debit or a credit. The other one is zero."""

    account_id: uuid.UUID
    fund_id: uuid.UUID
    debit: Decimal = ZERO
    credit: Decimal = ZERO
    sub_ledger: SubLedger | None = None
    cost_centre_id: uuid.UUID | None = None


class Unbalanced(ValueError):
    pass


def totals(lines: Sequence[Line]) -> tuple[Decimal, Decimal]:
    return sum((line.debit for line in lines), ZERO), sum((line.credit for line in lines), ZERO)


def settle_between_funds(lines: Sequence[Line], inter_fund_id: uuid.UUID) -> list[Line]:
    """Adds what one fund then owes another, so that the entry balances within each fund."""
    debit, credit = totals(lines)
    if debit != credit:
        raise Unbalanced
    surplus: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for line in lines:
        surplus[line.fund_id] += line.debit - line.credit
    added = [
        Line(inter_fund_id, fund_id, credit=amount)
        if amount > 0
        else Line(inter_fund_id, fund_id, debit=-amount)
        for fund_id, amount in surplus.items()
        if amount != 0
    ]
    return [*lines, *added]


def swapped(lines: Sequence[Line]) -> list[Line]:
    return [replace(line, debit=line.credit, credit=line.debit) for line in lines]


def closing_lines(
    balances: Mapping[tuple[uuid.UUID, uuid.UUID], Decimal],
    balance_account: Mapping[uuid.UUID, uuid.UUID],
) -> list[Line]:
    """Empties income and expense accounts into the balance of the fund they belong to.

    `balances` holds debit minus credit by account and fund.
    """
    lines: list[Line] = []
    result: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for (account_id, fund_id), balance in balances.items():
        if balance == 0:
            continue
        result[fund_id] += balance
        lines.append(_on_side(account_id, fund_id, -balance))
    lines += [
        _on_side(balance_account[fund_id], fund_id, balance)
        for fund_id, balance in result.items()
        if balance != 0
    ]
    return lines


def _on_side(account_id: uuid.UUID, fund_id: uuid.UUID, amount: Decimal) -> Line:
    if amount > 0:
        return Line(account_id, fund_id, debit=amount)
    return Line(account_id, fund_id, credit=-amount)


def digest(*parts: object) -> str:
    return hashlib.sha256(json.dumps(parts, default=str).encode()).hexdigest()


def line_facts(line: Line) -> list[str | None]:
    """A line as text, for digests and for telling whether two postings are the same."""
    return [
        str(line.account_id),
        str(line.fund_id),
        f"{line.debit:.2f}",
        f"{line.credit:.2f}",
        str(line.sub_ledger.kind) if line.sub_ledger else None,
        str(line.sub_ledger.id) if line.sub_ledger else None,
        str(line.cost_centre_id) if line.cost_centre_id else None,
    ]


def year_label(starts_on: date, ends_on: date) -> str:
    if starts_on.year == ends_on.year:
        return str(starts_on.year)
    return f"{starts_on.year}-{ends_on.year % 100:02}"


def add_months(first: date, months: int) -> date:
    """`first` is the first day of a month."""
    whole = first.year * 12 + first.month - 1 + months
    return date(whole // 12, whole % 12 + 1, 1)
