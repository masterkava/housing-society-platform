import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from app.core.fields import Day, Label, Name, Reason, ShortText, Version
from app.core.http import ApiModel
from app.modules.payments.api.schemas import ShareInput

NumberEnd = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9A-Za-z]{4}$")]
# Rupees that may be below zero, such as the balance of an account that is overdrawn.
Signed = Annotated[Decimal, Field(max_digits=18, decimal_places=2)]
Cell = Annotated[str, Field(max_length=1000)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Ids = Annotated[list[uuid.UUID], Field(max_length=200)]


class BankAccountInput(ApiModel):
    ledger_account_id: uuid.UUID
    bank_name: Name
    number_end: NumberEnd = Field(description="The last four characters of the account number")


class BankAccountChange(ApiModel):
    bank_name: Name
    number_end: NumberEnd
    version: Version


class BankAccountView(ApiModel):
    """A bank account of the books. `id` is empty until somebody says where it is kept."""

    id: uuid.UUID | None
    version: int | None
    ledger_account_id: uuid.UUID
    code: str
    name: str
    bank_name: str | None
    number_end: str | None
    book_balance: Decimal = Field(description="In the books today")
    bank_balance: Decimal | None = Field(description="At the end of the statements")
    since: date | None
    until: date | None = Field(description="The last day that the statements cover")
    lines_open: int = Field(description="At the bank, and matched to nothing")
    items_open: int = Field(description="In the books, and not at the bank yet")
    started: bool | None = Field(
        description="Whether the difference at the start is explained. Empty without statements"
    )
    reconciled_until: date | None
    waiting: uuid.UUID | None = Field(description="A reconciliation that waits for a decision")


class BankAccountList(ApiModel):
    items: list[BankAccountView]


class StatementLayout(ApiModel):
    """The titles of the columns in the file of this bank."""

    day: Title
    description: Title
    reference: Title | None = None
    money_out: Title | None = None
    money_in: Title | None = None
    amount: Title | None = None
    direction: Title | None = Field(default=None, description="The column with Cr and Dr")
    balance: Title | None = None


class StatementInput(ApiModel):
    rows: Annotated[
        list[Annotated[list[Cell], Field(max_length=60)]], Field(min_length=1, max_length=10_000)
    ] = Field(description="The cells of the file, as text")
    layout: StatementLayout | None = Field(
        default=None, description="Left out, the program uses the last one or finds it"
    )
    opening: Signed | None = Field(default=None, description="Only if the file has no balances")
    closing: Signed | None = None
    from_on: Day | None = None
    until_on: Day | None = None


class StatementImport(StatementInput):
    file_name: ShortText


class FileProblemView(ApiModel):
    code: str
    row: int | None = Field(description="In the file, counted from 1")
    detail: str | None


class FileLineView(ApiModel):
    on: date
    amount: Decimal
    description: str
    reference: str | None
    balance: Decimal | None
    known: bool = Field(description="An earlier file had it already")


class StatementCheck(ApiModel):
    titles: list[str]
    layout: StatementLayout | None
    from_on: date | None
    until_on: date | None
    opening: Decimal | None
    closing: Decimal | None
    line_count: int
    new_count: int
    skipped: int = Field(description="Rows below the titles without a date, such as totals")
    lines: list[FileLineView] = Field(description="The first ones, to look at")
    problems: list[FileProblemView] = Field(description="Empty, if the file can be added")


class BankStatementView(ApiModel):
    id: uuid.UUID
    file_name: str
    from_on: date
    until_on: date
    opening: Decimal
    closing: Decimal
    line_count: int
    added: int
    created_at: datetime
    added_by: str | None


class StatementImported(ApiModel):
    statement: BankStatementView
    matched: int = Field(description="Lines that the program matched by itself")


class StatementList(ApiModel):
    items: list[BankStatementView]
    next_cursor: str | None = None


class BookItemView(ApiModel):
    """A movement in the books. Below zero is money that went out."""

    id: uuid.UUID
    on: date
    amount: Decimal
    text: str
    who: str | None
    reference: str | None
    number: str | None
    entry_id: uuid.UUID | None
    payment_id: uuid.UUID | None
    cancels_with: uuid.UUID | None = Field(description="Another one that takes this one back")


class BookItemList(ApiModel):
    items: list[BookItemView]
    total: int


class SuggestionView(ApiModel):
    kind: Literal["entry", "cheque", "returned"] = Field(
        description="An entry to match, a cheque in hand that cleared, or one that was returned"
    )
    on: date
    text: str
    who: str | None
    reference: str | None
    item_id: uuid.UUID | None
    payment_id: uuid.UUID | None
    same_reference: bool
    same_name: bool
    clear: bool = Field(description="Nothing else fits, on either side")
    taken_by_me: bool


class BankMoveView(ApiModel):
    id: uuid.UUID
    on: date
    amount: Decimal
    description: str
    reference: str | None


class BankMatchView(ApiModel):
    id: uuid.UUID
    how: Literal["reference", "voucher", "recorded", "person", "start"]
    locked: bool = Field(description="A completed reconciliation relies on it")
    lines: list[BankMoveView]
    items: list[BookItemView]


class StatementLineView(BankMoveView):
    balance: Decimal | None
    match: BankMatchView | None
    suggestions: list[SuggestionView]
    voucher_id: uuid.UUID | None = Field(description="Prepared from this line, not posted yet")


class StatementLineList(ApiModel):
    items: list[StatementLineView]
    next_cursor: str | None = None


class TogetherInput(ApiModel):
    line_ids: Ids = Field(default=[])
    item_ids: Ids = Field(default=[])


class MatchesInput(ApiModel):
    matches: Annotated[list[TogetherInput], Field(min_length=1, max_length=200)]


class MatchedView(ApiModel):
    matched: int


class LineReceiptInput(ApiModel):
    shares: Annotated[list[ShareInput], Field(max_length=100)] = Field(
        description="Empty, if nobody recognises the money"
    )
    payer: ShortText | None = None
    note: Reason | None = None
    not_the_same: bool = Field(
        default=False, description="Somebody looked, and what fits is other money"
    )


class LineChequeInput(ApiModel):
    payment_id: uuid.UUID


class LineVouchersInput(ApiModel):
    line_ids: Annotated[list[uuid.UUID], Field(min_length=1, max_length=200)]
    account_id: uuid.UUID = Field(description="The income or expense that these are")
    narration: Reason


class CarriedInput(ApiModel):
    on: Day
    amount: Signed = Field(description="Below zero for a cheque that the society gave")
    description: ShortText
    reference: Label | None = None


class BankStartInput(ApiModel):
    waiting: Annotated[list[uuid.UUID], Field(max_length=500)] = Field(
        default=[], description="Of the books, what had not reached the bank yet"
    )
    carried: Annotated[list[CarriedInput], Field(max_length=100)] = Field(
        default=[], description="The same from the old books, which only brought their balance"
    )


class BankStartView(ApiModel):
    on: date
    bank_balance: Decimal
    book_balance: Decimal
    on_the_way: Decimal = Field(description="In the books, and not at the bank on that day")
    difference: Decimal = Field(description="What is still not explained")
    items: list[BookItemView]


class OutstandingView(ApiModel):
    on: date
    text: str
    who: str | None
    reference: str | None
    amount: Decimal
    entry_id: uuid.UUID | None


class PartView(ApiModel):
    rows: list[OutstandingView]
    total: Decimal


class BankFiguresView(ApiModel):
    as_of: date
    book_balance: Decimal
    not_received: PartView = Field(description="Received in the books, not at the bank")
    not_paid: PartView = Field(description="Paid in the books, not taken by the bank")
    only_in: PartView = Field(description="Received at the bank, not in the books")
    only_out: PartView = Field(description="Taken by the bank, not in the books")
    bank_balance: Decimal
    difference: Decimal = Field(description="Zero, once the start is explained")
    unexplained: int = Field(description="Lines at the bank that belong to nothing")


class ReconciliationInput(ApiModel):
    as_of: Day
    note: Reason | None = Field(
        default=None, description="Needed while something at the bank belongs to nothing"
    )


class ReconciliationReason(ApiModel):
    reason: Reason


class ReconciliationSummary(ApiModel):
    id: uuid.UUID
    bank_account_id: uuid.UUID
    as_of: date
    status: Literal["submitted", "completed", "returned", "withdrawn", "reopened"]
    book_balance: Decimal
    bank_balance: Decimal
    note: str | None
    reason: str | None
    prepared_at: datetime
    prepared_by: str | None
    prepared_by_me: bool
    completed_at: datetime | None
    completed_by: str | None


class ReconciliationView(ReconciliationSummary):
    figures: BankFiguresView
    books_changed: bool = Field(
        description="The books have another balance for that day by now. The next one shows why"
    )


class ReconciliationList(ApiModel):
    items: list[ReconciliationSummary]
    next_cursor: str | None = None
