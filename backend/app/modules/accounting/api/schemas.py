import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from app.core.fields import Day, Money, Name, Reason, ShortText, Version
from app.core.http import ApiModel
from app.modules.accounting.domain.charts import ChartKey
from app.modules.accounting.domain.ledger import (
    ZERO,
    AccountType,
    EntryType,
    Line,
    MoneyKind,
    PeriodStatus,
    SubLedger,
    SubLedgerKind,
    Treatment,
)

Code = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9A-Za-z][0-9A-Za-z.-]{0,19}$")
]
Narration = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]
FileKey = Annotated[str, StringConstraints(pattern=r"^[a-z-]{1,40}$")]
CloseKind = Literal["close_period", "reopen_period", "close_year"]
RequestStatus = Literal["proposed", "approved", "rejected", "withdrawn"]
VoucherStatus = Literal["draft", "submitted", "posted", "withdrawn"]
InterestKind = Literal["paid_out", "cumulative"]

MAX_LINES = 200


# Years and periods


class StartBooksInput(ApiModel):
    chart: ChartKey
    from_month: Day = Field(description="The first of the month from which the books are kept here")


class PeriodView(ApiModel):
    id: uuid.UUID
    number: int = Field(description="1 to 12 from the start of the year, 13 for adjustments")
    kind: Literal["month", "adjustment"]
    starts_on: date
    ends_on: date
    status: PeriodStatus


class YearView(ApiModel):
    id: uuid.UUID
    label: str
    starts_on: date
    ends_on: date
    status: Literal["open", "closed"]
    periods: list[PeriodView]


class CloseRequestView(ApiModel):
    id: uuid.UUID
    kind: CloseKind
    period_id: uuid.UUID
    year_id: uuid.UUID
    status: RequestStatus
    reason: str
    requested_by: str | None
    requested_by_me: bool
    requested_at: datetime
    decided_by: str | None
    decision_reason: str | None


class YearList(ApiModel):
    """Empty until the books have been started."""

    items: list[YearView]
    requests: list[CloseRequestView]


class ReasonInput(ApiModel):
    reason: Reason


class LedgerCheckView(ApiModel):
    key: str
    ok: bool
    detail: str | None


class LedgerCheckList(ApiModel):
    items: list[LedgerCheckView]


class ReadinessView(ApiModel):
    checks: list[LedgerCheckView] = Field(description="Closing is refused while one of them fails")
    waiting_vouchers: int
    unidentified: str | None = Field(description="Money received that nobody has explained yet")
    notes: list[LedgerCheckView] = Field(
        description="What other parts of the program say. They warn and do not stop the closing"
    )


# Accounts, funds and deposits


class AccountInput(ApiModel):
    code: Code
    name: Name
    type: AccountType
    parent_id: uuid.UUID | None = None
    heading: bool = False
    control: SubLedgerKind | None = None
    money: MoneyKind | None = None


class AccountUpdate(ApiModel):
    version: Version
    name: Name
    parent_id: uuid.UUID | None
    active: bool


class AccountView(ApiModel):
    id: uuid.UUID
    version: int
    code: str
    name: str
    type: AccountType
    parent_id: uuid.UUID | None
    heading: bool
    control: SubLedgerKind | None = Field(description="What every line on it must name")
    money: MoneyKind | None
    system_key: str | None = Field(description="Set if the program itself posts to it")
    fund_id: uuid.UUID | None = Field(description="Set if it holds the balance of this fund")
    active: bool


class AccountList(ApiModel):
    items: list[AccountView]


class FundInput(ApiModel):
    name: Name
    purpose: ShortText
    restricted: bool = True
    treatment: Treatment = Treatment.DIRECT
    account_code: Code = Field(description="Of the account that will hold its balance")


class FundUpdate(ApiModel):
    version: Version
    name: Name
    purpose: ShortText
    restricted: bool
    treatment: Treatment
    active: bool


class FundView(ApiModel):
    id: uuid.UUID
    version: int
    name: str
    purpose: str
    general: bool
    restricted: bool
    treatment: Treatment
    balance_account_id: uuid.UUID
    active: bool


class FundList(ApiModel):
    items: list[FundView]


class DepositInput(ApiModel):
    fund_id: uuid.UUID
    bank: Name
    reference: ShortText
    principal: Annotated[Money, Field(gt=0)]
    rate: Annotated[Decimal, Field(ge=0, le=100, decimal_places=4)] = Field(
        description="Percent a year"
    )
    starts_on: Day
    matures_on: Day
    interest: InterestKind


class DepositUpdate(DepositInput):
    version: Version


class DepositView(ApiModel):
    id: uuid.UUID
    version: int
    fund_id: uuid.UUID
    bank: str
    reference: str
    principal: Decimal
    rate: str
    starts_on: date
    matures_on: date
    interest: InterestKind
    in_books: Decimal = Field(description="What the ledger holds for it now")


class DepositList(ApiModel):
    items: list[DepositView]


# Vouchers and entries


class LineInput(ApiModel):
    account_id: uuid.UUID
    fund_id: uuid.UUID
    debit: Money = ZERO
    credit: Money = ZERO
    sub_ledger_kind: SubLedgerKind | None = None
    sub_ledger_id: uuid.UUID | None = None
    cost_centre_id: uuid.UUID | None = None

    def as_line(self) -> Line:
        named = self.sub_ledger_kind and self.sub_ledger_id
        return Line(
            self.account_id,
            self.fund_id,
            self.debit,
            self.credit,
            SubLedger(self.sub_ledger_kind, self.sub_ledger_id)
            if named and self.sub_ledger_kind and self.sub_ledger_id
            else None,
            self.cost_centre_id,
        )


class LineView(ApiModel):
    account_id: uuid.UUID
    account_code: str
    account_name: str
    fund_id: uuid.UUID
    fund_name: str
    debit: Decimal
    credit: Decimal
    sub_ledger_kind: SubLedgerKind | None
    sub_ledger_id: uuid.UUID | None
    sub_ledger_name: str | None
    cost_centre_id: uuid.UUID | None


class VoucherInput(ApiModel):
    entry_type: Literal[EntryType.ORDINARY, EntryType.AUDIT_ADJUSTMENT, EntryType.APPROPRIATION] = (
        EntryType.ORDINARY
    )
    entry_date: Day
    narration: Narration
    reference: ShortText | None = Field(
        default=None, description="A bill or cheque number. For an appropriation, the resolution"
    )
    reason: Reason | None = Field(default=None, description="Needed when the month is soft closed")
    lines: Annotated[list[LineInput], Field(max_length=MAX_LINES)]


class VoucherUpdate(VoucherInput):
    version: Version


class ProblemView(ApiModel):
    field: str
    code: str


class ExaminedView(ApiModel):
    """What would be posted, with the lines that the program adds between funds."""

    lines: list[LineView]
    added_lines: int
    debit: Decimal
    credit: Decimal
    difference: Decimal
    problems: list[ProblemView]


class VoucherSummary(ApiModel):
    id: uuid.UUID
    entry_type: EntryType
    status: VoucherStatus
    entry_date: date
    narration: str
    total: Decimal
    prepared_by: str | None
    prepared_by_me: bool
    updated_at: datetime


class VoucherPage(ApiModel):
    items: list[VoucherSummary]
    next_cursor: str | None


class VoucherView(VoucherSummary):
    version: int
    reference: str | None
    reason: str | None
    lines: list[LineView]
    examined: ExaminedView
    submitted_at: datetime | None
    decided_by: str | None
    decided_at: datetime | None
    decision_reason: str | None
    entry_id: uuid.UUID | None
    entry_number: str | None


class ReversalInput(ApiModel):
    entry_date: Day
    reason: Reason


class EntrySummary(ApiModel):
    id: uuid.UUID
    number: str
    entry_type: EntryType
    entry_date: date
    narration: str
    reference: str | None
    total: Decimal
    reversed: bool


class EntryPage(ApiModel):
    items: list[EntrySummary]
    next_cursor: str | None


class EntryRef(ApiModel):
    id: uuid.UUID
    number: str


class EntryView(EntrySummary):
    reason: str | None
    source_type: str
    reversible: bool
    reversed_by: EntryRef | None
    reverses: EntryRef | None
    in_adjustment_period: bool
    prepared_by: str | None
    posted_by: str | None
    posted_at: datetime
    lines: list[LineView]


# Statements


class StatementRow(ApiModel):
    name: str
    amount: Decimal
    previous: Decimal = Field(description="The same a year earlier")
    code: str | None
    account_id: uuid.UUID | None


class StatementSection(ApiModel):
    name: str
    rows: list[StatementRow]
    amount: Decimal
    previous: Decimal


class Statement(ApiModel):
    year: str
    year_closed: bool = Field(description="If not, the figures can still change")
    generated_at: datetime


class TrialBalanceRow(ApiModel):
    account_id: uuid.UUID
    code: str
    name: str
    type: AccountType
    debit: Decimal
    credit: Decimal


class TrialBalanceView(Statement):
    as_of: date
    rows: list[TrialBalanceRow]
    earlier_surplus: Decimal = Field(
        description="Surplus of earlier years that are not closed for good. Below zero, a deficit"
    )
    debit: Decimal
    credit: Decimal


class IncomeStatementView(Statement):
    since: date
    until: date
    income: list[StatementSection]
    expenses: list[StatementSection]
    total_income: StatementRow
    total_expenses: StatementRow
    surplus: StatementRow


class BalanceSheetView(Statement):
    as_of: date
    assets: list[StatementSection]
    liabilities: list[StatementSection]
    funds: list[StatementSection]
    surplus_this_year: StatementRow
    surplus_earlier: StatementRow
    total_assets: StatementRow
    total_liabilities_and_funds: StatementRow


class MoneyAccountRow(ApiModel):
    account_id: uuid.UUID
    code: str
    name: str
    opening: Decimal
    closing: Decimal


class ReceiptsPaymentsView(Statement):
    since: date
    until: date
    money: list[MoneyAccountRow]
    opening: Decimal
    receipts: list[StatementSection]
    total_receipts: Decimal
    payments: list[StatementSection]
    total_payments: Decimal
    closing: Decimal


class FundFigures(ApiModel):
    opening: Decimal
    added: Decimal
    used: Decimal
    closing: Decimal
    owed_by_members: Decimal
    in_bank: Decimal
    invested: Decimal
    owed_by_other_funds: Decimal
    elsewhere: Decimal


class FundStatementRow(FundFigures):
    fund_id: uuid.UUID
    name: str


class FundStatementView(Statement):
    since: date
    until: date
    rows: list[FundStatementRow]
    total: FundFigures | None


class LedgerLineView(ApiModel):
    line_id: uuid.UUID
    entry_id: uuid.UUID
    number: str
    entry_date: date
    narration: str
    fund_name: str
    sub_ledger_name: str | None
    debit: Decimal
    credit: Decimal
    balance: Decimal = Field(description="Debit minus credit up to this line")


class AccountLedgerView(ApiModel):
    account: AccountView
    since: date
    until: date
    opening: Decimal
    items: list[LedgerLineView]
    debit: Decimal
    credit: Decimal
    closing: Decimal
    next_cursor: str | None


class SubLedgerRow(ApiModel):
    id: uuid.UUID
    kind: SubLedgerKind
    name: str
    balance: Decimal


class SubLedgerList(ApiModel):
    as_of: date
    items: list[SubLedgerRow]
    total: Decimal


# Export


class ExportInput(ApiModel):
    start: Day
    end: Day = Field(description="The last day, in the same financial year")
    file: FileKey | None = Field(
        default=None, description="One file as CSV, for example `journal`. Left out: all, as a ZIP"
    )
