"""Statements, all worked out from the posted lines (FINANCIAL_ARCHITECTURE.md section 13).

Totals are part of every answer, because clients never calculate with money.
"""

import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import and_, case, func, or_, select, tuple_

from app.core.database import SocietyUnitOfWork
from app.core.errors import FieldError, Invalid
from app.core.paging import key_from_cursor
from app.core.records import get_row
from app.modules.accounting.application.balances import Moved, balances
from app.modules.accounting.application.common import READ_JOURNAL, Books, sub_ledger_of, year_of
from app.modules.accounting.domain.charts import SystemKey
from app.modules.accounting.domain.ledger import (
    DEBIT_SIDE,
    OF_ONE_YEAR,
    ZERO,
    AccountType,
    EntryType,
    SubLedger,
    SubLedgerKind,
)
from app.modules.accounting.infrastructure.tables import (
    Account,
    FinancialYear,
    Fund,
    JournalEntry,
    JournalLine,
    Period,
)
from app.shared.pagination import encode_key_cursor

_IN_ENTRY = and_(
    JournalEntry.society_id == JournalLine.society_id, JournalEntry.id == JournalLine.entry_id
)


@dataclass(frozen=True)
class Row:
    name: str
    amount: Decimal
    # The same a year earlier.
    previous: Decimal
    code: str | None = None
    account_id: uuid.UUID | None = None


@dataclass(frozen=True)
class Section:
    name: str
    rows: Sequence[Row]
    amount: Decimal
    previous: Decimal


def _year(uow: SocietyUnitOfWork, day: date, field: str) -> FinancialYear:
    year = year_of(uow, day)
    if year is None:
        raise Invalid(fields=[FieldError(field, "no_year", "The books have no year for this day")])
    return year


def _range(uow: SocietyUnitOfWork, since: date, until: date) -> FinancialYear:
    """Income starts at nothing every year, so a statement stays inside one."""
    year = _year(uow, until, "query.until")
    if since > until:
        raise Invalid(fields=[FieldError("query.since", "after_end", "Choose an earlier day")])
    if since < year.starts_on:
        raise Invalid(fields=[FieldError("query.since", "one_year", "Stay inside one year")])
    return year


def _year_before(day: date) -> date:
    """The last day of February stays the last day of February."""
    following = day + timedelta(days=1)
    if following.day == 1:
        return date(following.year - 1, following.month, 1) - timedelta(days=1)
    return date(day.year - 1, day.month, day.day)


def _by_account(
    found: Mapping[tuple[uuid.UUID, uuid.UUID], Moved],
) -> dict[uuid.UUID, Decimal]:
    """Debit minus credit."""
    result: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for (account_id, _), moved in found.items():
        result[account_id] += moved.net
    return result


# Trial balance


@dataclass(frozen=True)
class TrialRow:
    account: Account
    debit: Decimal
    credit: Decimal


@dataclass(frozen=True)
class TrialBalance:
    as_of: date
    year: FinancialYear
    rows: Sequence[TrialRow]
    # Income less expenses of earlier years that are not closed for good. Above zero is a surplus.
    earlier_surplus: Decimal
    debit: Decimal
    credit: Decimal


def trial_balance(
    uow: SocietyUnitOfWork, as_of: date, fund_id: uuid.UUID | None, *, adjustments: bool = True
) -> TrialBalance:
    """Before the closing entry of the year, so that it still shows income and expenses."""
    uow.authorise(READ_JOURNAL)
    books = Books(uow)
    year = _year(uow, as_of, "query.as_of")
    left_out = {EntryType.CLOSING} | (set() if adjustments else {EntryType.AUDIT_ADJUSTMENT})
    before = _by_account(balances(uow, until=year.starts_on - timedelta(days=1), fund_id=fund_id))
    during = _by_account(
        balances(uow, since=year.starts_on, until=as_of, without=left_out, fund_id=fund_id)
    )
    rows, earlier = [], ZERO
    for account in books.accounts.values():
        net = during.get(account.id, ZERO)
        if account.type in OF_ONE_YEAR:
            earlier -= before.get(account.id, ZERO)
        else:
            net += before.get(account.id, ZERO)
        if net:
            rows.append(TrialRow(account, max(net, ZERO), max(-net, ZERO)))
    return TrialBalance(
        as_of,
        year,
        rows,
        earlier,
        sum((row.debit for row in rows), max(-earlier, ZERO)),
        sum((row.credit for row in rows), max(earlier, ZERO)),
    )


# Income and expenditure


@dataclass(frozen=True)
class IncomeStatement:
    since: date
    until: date
    year: FinancialYear
    income: Sequence[Section]
    expenses: Sequence[Section]
    total_income: Row
    total_expenses: Row
    # Below zero is a deficit.
    surplus: Row


def income_statement(
    uow: SocietyUnitOfWork, since: date, until: date, fund_id: uuid.UUID | None
) -> IncomeStatement:
    uow.authorise(READ_JOURNAL)
    books, year = Books(uow), _range(uow, since, until)

    def amounts(first: date, last: date) -> dict[uuid.UUID, Decimal]:
        return _by_account(
            balances(uow, since=first, until=last, without=(EntryType.CLOSING,), fund_id=fund_id)
        )

    now = amounts(since, until)
    then = amounts(_year_before(since - timedelta(days=1)) + timedelta(days=1), _year_before(until))
    income = _sections(books, AccountType.INCOME, now, then)
    expenses = _sections(books, AccountType.EXPENSE, now, then)
    total_income, total_expenses = _total(income), _total(expenses)
    return IncomeStatement(
        since,
        until,
        year,
        income,
        expenses,
        total_income,
        total_expenses,
        Row(
            "surplus",
            total_income.amount - total_expenses.amount,
            total_income.previous - total_expenses.previous,
        ),
    )


def _sections(
    books: Books,
    type_: AccountType,
    now: Mapping[uuid.UUID, Decimal],
    then: Mapping[uuid.UUID, Decimal],
) -> list[Section]:
    """Accounts under their heading, each on the side where it normally stands."""
    sign = 1 if type_ in DEBIT_SIDE else -1
    grouped: dict[uuid.UUID | None, list[Row]] = defaultdict(list)
    for account in books.accounts.values():
        amount, previous = now.get(account.id, ZERO), then.get(account.id, ZERO)
        if account.type == type_ and (amount or previous):
            grouped[account.parent_id].append(
                # Adding zero turns "-0.00" into "0.00".
                Row(
                    account.name,
                    sign * amount + ZERO,
                    sign * previous + ZERO,
                    account.code,
                    account.id,
                )
            )
    return [
        Section(books.accounts[parent].name if parent else "", rows, *_sums(rows))
        for parent, rows in sorted(grouped.items(), key=lambda item: item[1][0].code or "")
    ]


def _sums(rows: Iterable[Row | Section]) -> tuple[Decimal, Decimal]:
    amount = previous = ZERO
    for row in rows:
        amount, previous = amount + row.amount, previous + row.previous
    return amount, previous


def _total(sections: Iterable[Row | Section]) -> Row:
    return Row("total", *_sums(sections))


# Balance sheet


@dataclass(frozen=True)
class BalanceSheet:
    as_of: date
    year: FinancialYear
    assets: Sequence[Section]
    liabilities: Sequence[Section]
    funds: Sequence[Section]
    # Income less expenses that no closing entry has carried to the funds yet.
    surplus_this_year: Row
    surplus_earlier: Row
    total_assets: Row
    total_liabilities_and_funds: Row


def balance_sheet(uow: SocietyUnitOfWork, as_of: date) -> BalanceSheet:
    uow.authorise(READ_JOURNAL)
    books, year = Books(uow), _year(uow, as_of, "query.as_of")
    earlier_day = _year_before(as_of)
    now, then = (_by_account(balances(uow, until=day)) for day in (as_of, earlier_day))
    assets, liabilities, funds = (
        _sections(books, type_, now, then)
        for type_ in (AccountType.ASSET, AccountType.LIABILITY, AccountType.EQUITY)
    )

    def unclosed(day: date, first: date | None) -> Decimal:
        found = _by_account(balances(uow, since=first, until=day))
        return -sum(
            (net for key, net in found.items() if books.accounts[key].type in OF_ONE_YEAR), ZERO
        )

    before = _year_before(year.starts_on - timedelta(days=1)) + timedelta(days=1)
    this_year = Row("this_year", unclosed(as_of, year.starts_on), unclosed(earlier_day, before))
    everything = Row("all", unclosed(as_of, None), unclosed(earlier_day, None))
    earlier = Row(
        "earlier",
        everything.amount - this_year.amount,
        everything.previous - this_year.previous,
    )
    return BalanceSheet(
        as_of,
        year,
        assets,
        liabilities,
        funds,
        this_year,
        earlier,
        _total(assets),
        _total([*liabilities, *funds, this_year, earlier]),
    )


# Receipts and payments


@dataclass(frozen=True)
class MoneyRow:
    account: Account
    opening: Decimal
    closing: Decimal


@dataclass(frozen=True)
class ReceiptsAndPayments:
    since: date
    until: date
    year: FinancialYear
    money: Sequence[MoneyRow]
    opening: Decimal
    receipts: Sequence[Section]
    total_receipts: Decimal
    payments: Sequence[Section]
    total_payments: Decimal
    closing: Decimal


def receipts_and_payments(uow: SocietyUnitOfWork, since: date, until: date) -> ReceiptsAndPayments:
    """What came into cash and bank and what went out, by the account on the other side.

    A transfer between two of them is neither. What the opening entry brought was there already.
    """
    uow.authorise(READ_JOURNAL)
    books, year = Books(uow), _range(uow, since, until)
    inter_fund = books.system[SystemKey.INTER_FUND].id
    money = {row.id for row in books.accounts.values() if row.money}
    start = _by_account(balances(uow, until=since - timedelta(days=1)))
    brought = _by_account(balances(uow, since=since, until=until, only=(EntryType.OPENING,)))
    end = _by_account(balances(uow, until=until))
    rows = [
        MoneyRow(
            account,
            start.get(account.id, ZERO) + brought.get(account.id, ZERO),
            end.get(account.id, ZERO),
        )
        for account in books.accounts.values()
        if account.id in money and (account.id in start or account.id in end)
    ]
    touching = (
        select(JournalLine.entry_id)
        .join(JournalEntry, _IN_ENTRY)
        .where(
            JournalLine.society_id == uow.society_id,
            JournalLine.account_id.in_(money),
            JournalLine.entry_date.between(since, until),
            JournalEntry.entry_type != EntryType.OPENING,
        )
    )
    # A reversal takes a receipt or payment back. It is not a second one the other way.
    taken_back = JournalEntry.entry_type == EntryType.REVERSAL
    debit, credit = JournalLine.debit, JournalLine.credit
    other_side = uow.session.execute(
        select(
            JournalLine.account_id,
            func.sum(case((taken_back, -debit), else_=credit)),
            func.sum(case((taken_back, -credit), else_=debit)),
        )
        .join(JournalEntry, _IN_ENTRY)
        .where(
            JournalLine.society_id == uow.society_id,
            JournalLine.entry_id.in_(touching),
            JournalLine.account_id.not_in({*money, inter_fund}),
        )
        .group_by(JournalLine.account_id)
    ).all()
    came = {account: amount for account, amount, _ in other_side if amount}
    went = {account: amount for account, _, amount in other_side if amount}
    receipts, payments = _by_heading(books, came), _by_heading(books, went)
    return ReceiptsAndPayments(
        since,
        until,
        year,
        rows,
        sum((row.opening for row in rows), ZERO),
        receipts,
        _total(receipts).amount,
        payments,
        _total(payments).amount,
        sum((row.closing for row in rows), ZERO),
    )


def _by_heading(books: Books, amounts: Mapping[uuid.UUID, Decimal]) -> list[Section]:
    grouped: dict[uuid.UUID | None, list[Row]] = defaultdict(list)
    for account in books.accounts.values():
        if account.id in amounts:
            grouped[account.parent_id].append(
                Row(account.name, amounts[account.id], ZERO, account.code, account.id)
            )
    return [
        Section(books.accounts[parent].name if parent else "", rows, *_sums(rows))
        for parent, rows in grouped.items()
    ]


# Funds


@dataclass(frozen=True)
class FundRow:
    fund: Fund
    opening: Decimal
    added: Decimal
    used: Decimal
    closing: Decimal
    # Where the closing balance is. These five add up to it.
    owed_by_members: Decimal
    in_bank: Decimal
    invested: Decimal
    owed_by_other_funds: Decimal
    elsewhere: Decimal


@dataclass(frozen=True)
class FundStatement:
    since: date
    until: date
    year: FinancialYear
    rows: Sequence[FundRow]
    total: FundRow | None


_ON_THE_WAY = frozenset(
    {SystemKey.CHEQUES_IN_HAND, SystemKey.GATEWAY_CLEARING, SystemKey.GATEWAY_DISPUTES}
)


def fund_statement(uow: SocietyUnitOfWork, since: date, until: date) -> FundStatement:
    """What each fund got and spent, and whether the money for it is really there.

    It gives the same figures whether a society posts to the fund directly or through income and
    expenses, because both count here.
    """
    uow.authorise(READ_JOURNAL)
    books, year = Books(uow), _range(uow, since, until)
    counts = {row.balance_account_id for row in books.funds.values()} | {
        row.id for row in books.accounts.values() if row.type in OF_ONE_YEAR
    }

    def total(found: Mapping[tuple[uuid.UUID, uuid.UUID], Moved]) -> dict[uuid.UUID, Moved]:
        result: dict[uuid.UUID, Moved] = defaultdict(Moved)
        for (account_id, fund_id), moved in found.items():
            if account_id in counts:
                before = result[fund_id]
                result[fund_id] = Moved(before.debit + moved.debit, before.credit + moved.credit)
        return result

    start = total(balances(uow, until=since - timedelta(days=1)))
    brought = total(balances(uow, since=since, until=until, only=(EntryType.OPENING,)))
    ordinary = total(
        balances(
            uow,
            since=since,
            until=until,
            without=(EntryType.OPENING, EntryType.CLOSING, EntryType.REVERSAL),
        )
    )
    # A reversal takes back, and is not a new contribution or a new cost.
    taken_back = total(balances(uow, since=since, until=until, only=(EntryType.REVERSAL,)))
    held = balances(uow, until=until)
    rows = []
    for fund in books.funds.values():
        opening = -(start[fund.id].net + brought[fund.id].net)
        added = ordinary[fund.id].credit - taken_back[fund.id].debit
        used = ordinary[fund.id].debit - taken_back[fund.id].credit
        places = _where_it_is(books, held, fund.id)
        rows.append(FundRow(fund, opening, added, used, opening + added - used, *places))
    return FundStatement(since, until, year, rows, _fund_total(rows))


def _where_it_is(
    books: Books, held: Mapping[tuple[uuid.UUID, uuid.UUID], Moved], fund_id: uuid.UUID
) -> tuple[Decimal, Decimal, Decimal, Decimal, Decimal]:
    members = in_bank = invested = other_funds = elsewhere = ZERO
    for (account_id, of_fund), moved in held.items():
        account = books.accounts[account_id]
        counted = account.type in OF_ONE_YEAR or account_id in books.fund_of_balance
        if of_fund != fund_id or counted:
            continue
        if (
            account.type == AccountType.ASSET
            and account.control == SubLedgerKind.RECEIVABLE_ACCOUNT
        ):
            members += moved.net
        elif account.money or account.system_key in _ON_THE_WAY:
            in_bank += moved.net
        elif account.control == SubLedgerKind.INVESTMENT:
            invested += moved.net
        elif account.system_key == SystemKey.INTER_FUND:
            other_funds += moved.net
        else:
            elsewhere += moved.net
    return members, in_bank, invested, other_funds, elsewhere


def _fund_total(rows: Sequence[FundRow]) -> FundRow | None:
    if not rows:
        return None

    def added_up(name: str) -> Decimal:
        return sum((getattr(row, name) for row in rows), ZERO)

    names = (
        "opening",
        "added",
        "used",
        "closing",
        "owed_by_members",
        "in_bank",
        "invested",
        "owed_by_other_funds",
        "elsewhere",
    )
    return FundRow(rows[0].fund, *(added_up(name) for name in names))


# One account


@dataclass(frozen=True)
class LedgerLine:
    entry: JournalEntry
    line_id: uuid.UUID
    fund_id: uuid.UUID
    sub_ledger: SubLedger | None
    cost_centre_id: uuid.UUID | None
    debit: Decimal
    credit: Decimal
    # Debit minus credit up to and including this line.
    balance: Decimal


@dataclass(frozen=True)
class AccountLedger:
    account: Account
    since: date
    until: date
    opening: Decimal
    lines: Sequence[LedgerLine]
    debit: Decimal
    credit: Decimal
    closing: Decimal
    next_cursor: str | None


def account_ledger(
    uow: SocietyUnitOfWork,
    account_id: uuid.UUID,
    since: date,
    until: date,
    *,
    fund_id: uuid.UUID | None,
    sub_ledger_id: uuid.UUID | None,
    limit: int,
    cursor: str | None,
) -> AccountLedger:
    """Each line with the balance after it. Income and expenses start at nothing every year."""
    uow.authorise(READ_JOURNAL)
    account = get_row(uow, Account, account_id)
    year = _range(uow, since, until)
    mine = [
        JournalLine.society_id == uow.society_id,
        JournalLine.account_id == account_id,
        JournalLine.entry_date <= until,
    ]
    if account.type in OF_ONE_YEAR:
        mine.append(JournalLine.entry_date >= year.starts_on)
    if fund_id:
        mine.append(JournalLine.fund_id == fund_id)
    if sub_ledger_id:
        mine.append(JournalLine.sub_ledger_id == sub_ledger_id)
    net = JournalLine.debit - JournalLine.credit
    inside = JournalLine.entry_date >= since
    opening, debit, credit = uow.session.execute(
        select(
            func.coalesce(func.sum(net).filter(~inside), ZERO),
            func.coalesce(func.sum(JournalLine.debit).filter(inside), ZERO),
            func.coalesce(func.sum(JournalLine.credit).filter(inside), ZERO),
        ).where(*mine)
    ).one()
    running = (
        select(
            JournalLine.id,
            func.sum(net).over(order_by=(JournalLine.entry_date, JournalLine.id)).label("balance"),
        )
        .where(*mine)
        .subquery()
    )
    query = (
        select(JournalLine, JournalEntry, running.c.balance)
        .join(running, running.c.id == JournalLine.id)
        .join(JournalEntry, _IN_ENTRY)
        .where(JournalLine.society_id == uow.society_id, inside)
        .order_by(JournalLine.entry_date, JournalLine.id)
        .limit(limit + 1)
    )
    if cursor:
        day, last_id = day_from_cursor(cursor)
        query = query.where(tuple_(JournalLine.entry_date, JournalLine.id) > tuple_(day, last_id))
    found = uow.session.execute(query).all()
    lines = [
        LedgerLine(
            entry,
            line.id,
            line.fund_id,
            sub_ledger_of(line.sub_ledger_kind, line.sub_ledger_id),
            line.cost_centre_id,
            line.debit,
            line.credit,
            balance,
        )
        for line, entry, balance in found[:limit]
    ]
    last = lines[-1] if len(found) > limit else None
    return AccountLedger(
        account,
        since,
        until,
        opening,
        lines,
        debit,
        credit,
        opening + debit - credit,
        encode_key_cursor(str(last.entry.entry_date), last.line_id) if last else None,
    )


def day_from_cursor(cursor: str) -> tuple[date, uuid.UUID]:
    text, last_id = key_from_cursor(cursor)
    try:
        return date.fromisoformat(text), last_id
    except ValueError as error:
        raise Invalid(
            fields=[FieldError("query.cursor", "cursor_invalid", "Unknown cursor")]
        ) from error


@dataclass(frozen=True)
class SubLedgerBalance:
    sub_ledger: SubLedger
    balance: Decimal


@dataclass(frozen=True)
class SubLedgers:
    account: Account
    as_of: date
    rows: Sequence[SubLedgerBalance]
    total: Decimal


def sub_ledger_balances(uow: SocietyUnitOfWork, account_id: uuid.UUID, as_of: date) -> SubLedgers:
    """Who or what a control account consists of. These are the same lines, so it adds up."""
    uow.authorise(READ_JOURNAL)
    account = get_row(uow, Account, account_id)
    rows = uow.session.execute(
        select(
            JournalLine.sub_ledger_kind,
            JournalLine.sub_ledger_id,
            func.sum(JournalLine.debit - JournalLine.credit),
        )
        .where(
            JournalLine.society_id == uow.society_id,
            JournalLine.account_id == account_id,
            JournalLine.entry_date <= as_of,
            JournalLine.sub_ledger_id.is_not(None),
        )
        .group_by(JournalLine.sub_ledger_kind, JournalLine.sub_ledger_id)
        .having(func.sum(JournalLine.debit - JournalLine.credit) != 0)
    )
    found = [
        SubLedgerBalance(ref, balance)
        for kind, row_id, balance in rows
        if (ref := sub_ledger_of(kind, row_id))
    ]
    return SubLedgers(account, as_of, found, sum((row.balance for row in found), ZERO))


# The journal itself


@dataclass(frozen=True)
class EntryShown:
    entry: JournalEntry
    lines: Sequence[JournalLine]
    reversed_by: JournalEntry | None
    reverses: JournalEntry | None
    period: Period


def read_entry(uow: SocietyUnitOfWork, entry_id: uuid.UUID) -> EntryShown:
    uow.authorise(READ_JOURNAL)
    entry = get_row(uow, JournalEntry, entry_id)
    lines = uow.session.scalars(
        select(JournalLine)
        .where(JournalLine.society_id == uow.society_id, JournalLine.entry_id == entry_id)
        .order_by(JournalLine.position)
    ).all()
    reversed_by = uow.session.scalar(
        select(JournalEntry).where(
            JournalEntry.society_id == uow.society_id, JournalEntry.reverses_id == entry_id
        )
    )
    reverses = get_row(uow, JournalEntry, entry.reverses_id) if entry.reverses_id else None
    return EntryShown(entry, lines, reversed_by, reverses, get_row(uow, Period, entry.period_id))


def totals_of(uow: SocietyUnitOfWork, entries: Sequence[JournalEntry]) -> dict[uuid.UUID, Decimal]:
    """What people entered. The lines that the program added between funds would count it twice."""
    added = {
        row.entry_id: row.debit
        for row in uow.session.execute(
            select(JournalLine.entry_id, func.sum(JournalLine.debit).label("debit"))
            .join(
                Account,
                and_(
                    Account.society_id == JournalLine.society_id,
                    Account.id == JournalLine.account_id,
                ),
            )
            .where(
                JournalLine.society_id == uow.society_id,
                JournalLine.entry_id.in_([entry.id for entry in entries]),
                Account.system_key == SystemKey.INTER_FUND,
            )
            .group_by(JournalLine.entry_id)
        )
    }
    return {entry.id: entry.total - added.get(entry.id, ZERO) for entry in entries}


@dataclass(frozen=True)
class DayBook:
    entries: Sequence[JournalEntry]
    # By entry, see `totals_of`.
    totals: Mapping[uuid.UUID, Decimal]
    reversed_ids: frozenset[uuid.UUID]
    next_cursor: str | None


def day_book(
    uow: SocietyUnitOfWork,
    *,
    since: date | None,
    until: date | None,
    search: str | None,
    limit: int,
    cursor: str | None,
) -> DayBook:
    """Every entry, the latest day first."""
    uow.authorise(READ_JOURNAL)
    query = select(JournalEntry).where(JournalEntry.society_id == uow.society_id)
    if since:
        query = query.where(JournalEntry.entry_date >= since)
    if until:
        query = query.where(JournalEntry.entry_date <= until)
    if search:
        columns = (JournalEntry.number, JournalEntry.narration, JournalEntry.reference)
        query = query.where(or_(*(column.icontains(search, autoescape=True) for column in columns)))
    if cursor:
        day, last_id = day_from_cursor(cursor)
        query = query.where(tuple_(JournalEntry.entry_date, JournalEntry.id) < tuple_(day, last_id))
    rows = uow.session.scalars(
        query.order_by(JournalEntry.entry_date.desc(), JournalEntry.id.desc()).limit(limit + 1)
    ).all()
    shown = rows[:limit]
    reversed_ids = uow.session.scalars(
        select(JournalEntry.reverses_id).where(
            JournalEntry.society_id == uow.society_id,
            JournalEntry.reverses_id.in_([row.id for row in shown]),
        )
    )
    last = shown[-1] if len(rows) > limit else None
    return DayBook(
        shown,
        totals_of(uow, shown),
        frozenset(found for found in reversed_ids if found),
        encode_key_cursor(str(last.entry_date), last.id) if last else None,
    )
