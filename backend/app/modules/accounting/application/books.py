"""Starting the books, and the chart of accounts, funds and deposits in them."""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid
from app.core.records import apply, created, get_row, touch
from app.modules.accounting.application.common import (
    MANAGE_CHART,
    PREPARE_CLOSE,
    READ_JOURNAL,
    Books,
    BooksNotStarted,
    audit,
    years_of,
)
from app.modules.accounting.domain.charts import CHARTS, ChartKey, SystemKey
from app.modules.accounting.domain.ledger import (
    AccountType,
    MoneyKind,
    PeriodStatus,
    SubLedgerKind,
    Treatment,
    add_months,
    year_label,
)
from app.modules.accounting.infrastructure.tables import (
    Account,
    FinancialYear,
    Fund,
    Investment,
    JournalLine,
    Period,
)
from app.modules.society.public import financial_year_start_month
from app.shared.identifiers import new_id


class BooksStarted(Conflict):
    code = "accounting.books_started"
    title = "The books of this society were started already"


class CodeTaken(Conflict):
    code = "accounting.code_taken"
    title = "Another account has this code"


class AccountInUse(Conflict):
    code = "accounting.account_in_use"
    title = "This account still has a balance, or the program needs it"


class CertificateKnown(Conflict):
    code = "accounting.certificate_known"
    title = "A deposit with this certificate is recorded already"


class DepositFundFixed(Conflict):
    code = "accounting.deposit_fund_fixed"
    title = "A deposit stays with its fund"


# Starting


def start_books(uow: SocietyUnitOfWork, clock: Clock, chart: ChartKey, from_month: date) -> None:
    """`from_month` is the first month kept here. Its year has no months before it."""
    uow.authorise(MANAGE_CHART)
    uow.lock("accounting-years")
    if years_of(uow):
        raise BooksStarted
    if from_month.day != 1:
        raise Invalid(fields=[FieldError("body.from_month", "first_of_month", "Choose the 1st")])
    start_month = financial_year_start_month(uow)
    starts_on = date(from_month.year - (from_month.month < start_month), start_month, 1)
    year = _add_year(uow, clock, starts_on, from_month)
    _add_chart(uow, clock, chart)
    audit(uow, clock, "books.started", "financial_year", year.id, {"from": from_month})


def add_next_year(uow: SocietyUnitOfWork, clock: Clock) -> FinancialYear:
    uow.authorise(PREPARE_CLOSE)
    uow.lock("accounting-years")
    years = years_of(uow)
    if not years:
        raise BooksNotStarted
    starts_on = years[0].ends_on + timedelta(days=1)
    year = _add_year(uow, clock, starts_on, starts_on)
    audit(uow, clock, "year.added", "financial_year", year.id, {"year": year.label})
    return year


def _add_year(
    uow: SocietyUnitOfWork, clock: Clock, starts_on: date, from_month: date
) -> FinancialYear:
    ends_on = add_months(starts_on, 12) - timedelta(days=1)
    year = FinancialYear(
        id=new_id(),
        society_id=uow.society_id,
        label=year_label(starts_on, ends_on),
        starts_on=starts_on,
        ends_on=ends_on,
        status="open",
        created_at=clock.now(),
        created_by=uow.context.actor.user_id,
    )
    uow.session.add(year)
    uow.session.flush()
    months = [
        (number, "month", first, add_months(first, 1) - timedelta(days=1))
        for number in range(1, 13)
        if (first := add_months(starts_on, number - 1)) >= from_month
    ]
    for number, kind, first, last in [*months, (13, "adjustment", ends_on, ends_on)]:
        uow.session.add(
            Period(
                id=new_id(),
                society_id=uow.society_id,
                year_id=year.id,
                number=number,
                kind=kind,
                starts_on=first,
                ends_on=last,
                status=PeriodStatus.FUTURE,
            )
        )
    uow.session.flush()
    return year


def _add_chart(uow: SocietyUnitOfWork, clock: Clock, key: ChartKey) -> None:
    ids: dict[str, uuid.UUID] = {}
    for heading in CHARTS[key].headings:
        parent = _account(uow, clock, heading.code, heading.name, heading.type, heading=True)
        uow.session.flush()
        for one in heading.accounts:
            row = _account(
                uow,
                clock,
                one.code,
                one.name,
                heading.type,
                parent_id=parent.id,
                control=one.control,
                money=one.money,
                system_key=one.key,
            )
            ids[one.code] = row.id
    uow.session.flush()
    for fund in CHARTS[key].funds:
        uow.session.add(
            Fund(
                **created(uow, clock),
                name=fund.name,
                purpose=fund.purpose,
                general=fund.general,
                restricted=fund.restricted,
                treatment=fund.treatment,
                balance_account_id=ids[fund.balance_code],
                active=True,
            )
        )
    uow.session.flush()


def _account(
    uow: SocietyUnitOfWork, clock: Clock, code: str, name: str, type_: AccountType, **more: Any
) -> Account:
    row = Account(
        **created(uow, clock),
        code=code,
        name=name,
        type=type_,
        **{"heading": False, "active": True, **more},
    )
    uow.session.add(row)
    return row


# Accounts


@dataclass(frozen=True)
class AccountDetails:
    code: str
    name: str
    type: AccountType
    parent_id: uuid.UUID | None
    heading: bool
    control: SubLedgerKind | None
    money: MoneyKind | None


def read_books(uow: SocietyUnitOfWork) -> Books:
    uow.authorise(READ_JOURNAL)
    return Books(uow)


def add_account(uow: SocietyUnitOfWork, clock: Clock, new: AccountDetails) -> Account:
    uow.authorise(MANAGE_CHART)
    uow.lock("accounting-chart")
    books = Books(uow)
    if any(row.code == new.code for row in books.accounts.values()):
        raise CodeTaken
    problems = []
    if new.heading and (new.parent_id or new.control or new.money):
        problems.append(FieldError("body.heading", "heading_alone", "A heading has no details"))
    if new.money and (new.type is not AccountType.ASSET or new.control):
        problems.append(FieldError("body.money", "money_is_asset", "Money is an asset"))
    if new.control is SubLedgerKind.INVESTMENT and new.type is not AccountType.ASSET:
        problems.append(FieldError("body.control", "money_is_asset", "A deposit is an asset"))
    if new.control is SubLedgerKind.RECEIVABLE_ACCOUNT:
        # Only bills and receipts may post there, and they use the accounts of the template.
        problems.append(FieldError("body.control", "not_offered", "Choose something else"))
    if new.parent_id is not None:
        problems += _parent_problems(books, new.parent_id, new.type)
    if problems:
        raise Invalid(fields=problems)
    row = _account(
        uow,
        clock,
        new.code,
        new.name,
        new.type,
        parent_id=new.parent_id,
        heading=new.heading,
        control=new.control,
        money=new.money,
    )
    uow.session.flush()
    audit(uow, clock, "account.added", "account", row.id, {"code": row.code, "name": row.name})
    return row


def _parent_problems(books: Books, parent_id: uuid.UUID, type_: str) -> list[FieldError]:
    parent = books.accounts.get(parent_id)
    if parent is None or not parent.heading or parent.type != type_:
        return [FieldError("body.parent_id", "wrong_heading", "Choose a heading of the same type")]
    return []


def change_account(
    uow: SocietyUnitOfWork,
    clock: Clock,
    account_id: uuid.UUID,
    based_on: int,
    *,
    name: str,
    parent_id: uuid.UUID | None,
    active: bool,
) -> Account:
    """What kind of account it is never changes, because entries were posted on that basis."""
    uow.authorise(MANAGE_CHART)
    uow.lock("accounting-chart")
    row = get_row(uow, Account, account_id, lock=True)
    books = Books(uow)
    if parent_id is not None:
        problems = _parent_problems(books, parent_id, row.type)
        if row.heading or problems:
            raise Invalid(
                fields=problems or [FieldError("body.parent_id", "heading_alone", "Not here")]
            )
    if row.active and not active:
        fund = books.fund_of_balance.get(row.id)
        used_inside = any(one.parent_id == row.id and one.active for one in books.accounts.values())
        if row.system_key or (fund and fund.active) or used_inside or _has_balance(uow, row.id):
            raise AccountInUse
    touch(uow, clock, row, based_on)
    changed = apply(row, {"name": name, "parent_id": parent_id, "active": active})
    _audit_changes(uow, clock, "account.changed", "account", row.id, changed)
    return row


def _has_balance(uow: SocietyUnitOfWork, account_id: uuid.UUID) -> bool:
    balances = uow.session.execute(
        select(func.sum(JournalLine.debit - JournalLine.credit))
        .where(JournalLine.society_id == uow.society_id, JournalLine.account_id == account_id)
        .group_by(JournalLine.fund_id, JournalLine.sub_ledger_id)
    ).scalars()
    return any(balance != 0 for balance in balances)


def _audit_changes(
    uow: SocietyUnitOfWork,
    clock: Clock,
    what: str,
    table: str,
    object_id: uuid.UUID,
    changed: Mapping[str, tuple[Any, Any]],
) -> None:
    audit(
        uow, clock, what, table, object_id, {name: str(new) for name, (_, new) in changed.items()}
    )


# Funds


@dataclass(frozen=True)
class FundDetails:
    name: str
    purpose: str
    restricted: bool
    treatment: Treatment


def add_fund(uow: SocietyUnitOfWork, clock: Clock, new: FundDetails, code: str) -> Fund:
    """A fund always comes with its own balance account."""
    uow.authorise(MANAGE_CHART)
    uow.lock("accounting-chart")
    books = Books(uow)
    if any(row.code == code for row in books.accounts.values()):
        raise CodeTaken
    parent = books.accounts[books.general.balance_account_id].parent_id
    balance = _account(uow, clock, code, new.name, AccountType.EQUITY, parent_id=parent)
    uow.session.flush()
    row = Fund(
        **created(uow, clock),
        name=new.name,
        purpose=new.purpose,
        general=False,
        restricted=new.restricted,
        treatment=new.treatment,
        balance_account_id=balance.id,
        active=True,
    )
    uow.session.add(row)
    uow.session.flush()
    audit(uow, clock, "fund.added", "fund", row.id, {"name": new.name, "treatment": new.treatment})
    return row


def change_fund(
    uow: SocietyUnitOfWork,
    clock: Clock,
    fund_id: uuid.UUID,
    based_on: int,
    new: FundDetails,
    *,
    active: bool,
) -> Fund:
    uow.authorise(MANAGE_CHART)
    uow.lock("accounting-chart")
    row = get_row(uow, Fund, fund_id, lock=True)
    if row.general and (new.treatment is not Treatment.THROUGH_STATEMENT or not active):
        raise Invalid(
            fields=[FieldError("body.treatment", "general_fund", "The general fund stays as it is")]
        )
    if row.active and not active and _fund_has_balance(uow, row.id):
        raise AccountInUse
    touch(uow, clock, row, based_on)
    changed = apply(
        row,
        {
            "name": new.name,
            "purpose": new.purpose,
            "restricted": new.restricted,
            "treatment": new.treatment,
            "active": active,
        },
    )
    _audit_changes(uow, clock, "fund.changed", "fund", row.id, changed)
    return row


def _fund_has_balance(uow: SocietyUnitOfWork, fund_id: uuid.UUID) -> bool:
    balances = uow.session.execute(
        select(func.sum(JournalLine.debit - JournalLine.credit))
        .where(JournalLine.society_id == uow.society_id, JournalLine.fund_id == fund_id)
        .group_by(JournalLine.account_id)
    ).scalars()
    return any(balance != 0 for balance in balances)


# Deposits


@dataclass(frozen=True)
class InvestmentDetails:
    fund_id: uuid.UUID
    bank: str
    reference: str
    principal: Decimal
    rate: Decimal
    starts_on: date
    matures_on: date
    interest: str


@dataclass(frozen=True)
class InvestmentInBooks:
    investment: Investment
    # What the ledger holds for it. It differs from the principal until its vouchers are posted,
    # and when interest is added to the deposit.
    in_books: Decimal


def list_investments(uow: SocietyUnitOfWork) -> list[InvestmentInBooks]:
    uow.authorise(READ_JOURNAL)
    rows = uow.session.scalars(
        select(Investment)
        .where(Investment.society_id == uow.society_id)
        .order_by(Investment.matures_on, Investment.id)
    ).all()
    amounts = _posted_to_deposits(uow)
    return [InvestmentInBooks(row, amounts.get(row.id, Decimal("0.00"))) for row in rows]


def _posted_to_deposits(uow: SocietyUnitOfWork) -> dict[uuid.UUID, Decimal]:
    rows = uow.session.execute(
        select(JournalLine.sub_ledger_id, func.sum(JournalLine.debit - JournalLine.credit))
        .where(
            JournalLine.society_id == uow.society_id,
            JournalLine.sub_ledger_kind == SubLedgerKind.INVESTMENT,
        )
        .group_by(JournalLine.sub_ledger_id)
    )
    return {found: amount for found, amount in rows if found is not None}


def save_investment(
    uow: SocietyUnitOfWork,
    clock: Clock,
    new: InvestmentDetails,
    investment_id: uuid.UUID | None = None,
    based_on: int = 0,
) -> Investment:
    """Records the certificate. The money moves with a voucher that names it."""
    uow.authorise(MANAGE_CHART)
    uow.lock("accounting-chart")
    row = get_row(uow, Investment, investment_id, lock=True) if investment_id else None
    if row is not None and row.fund_id != new.fund_id:
        raise DepositFundFixed
    books = Books(uow)
    fund = books.funds.get(new.fund_id)
    problems = []
    if fund is None or not fund.active:
        problems.append(FieldError("body.fund_id", "unknown_fund", "Choose a fund"))
    if new.matures_on <= new.starts_on:
        problems.append(FieldError("body.matures_on", "before_start", "Choose a later day"))
    if problems:
        raise Invalid(fields=problems)
    same = uow.session.scalar(
        select(Investment.id).where(
            Investment.society_id == uow.society_id,
            Investment.bank == new.bank,
            Investment.reference == new.reference,
        )
    )
    if same not in (None, investment_id):
        raise CertificateKnown
    values = {
        "bank": new.bank,
        "reference": new.reference,
        "principal": new.principal,
        "rate": new.rate,
        "starts_on": new.starts_on,
        "matures_on": new.matures_on,
        "interest": new.interest,
    }
    if row is None:
        account = books.system[SystemKey.FIXED_DEPOSITS]
        row = Investment(
            **created(uow, clock), **values, fund_id=new.fund_id, account_id=account.id
        )
        uow.session.add(row)
        uow.session.flush()
        audit(uow, clock, "deposit.recorded", "investment", row.id, {"reference": new.reference})
        return row
    touch(uow, clock, row, based_on)
    _audit_changes(uow, clock, "deposit.changed", "investment", row.id, apply(row, values))
    return row
