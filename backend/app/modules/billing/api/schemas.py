import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field

from app.core.fields import Day, Label, Money, Name, Reason, ShortText
from app.core.http import ApiModel
from app.modules.accounting.public import ZERO, Line, SubLedger, SubLedgerKind

OpeningStatus = Literal["draft", "submitted", "posted"]
ComponentKind = Literal["principal", "interest", "tax"]
MAX_ROWS = 5_000


class ReasonInput(ApiModel):
    reason: Reason


class OpeningLine(ApiModel):
    account_id: uuid.UUID
    fund_id: uuid.UUID
    debit: Money = ZERO
    credit: Money = ZERO
    sub_ledger_kind: SubLedgerKind | None = Field(
        default=None, description="Left out for what flats owe or have paid in advance"
    )
    sub_ledger_id: uuid.UUID | None = None

    def as_line(self) -> Line:
        of = (
            SubLedger(self.sub_ledger_kind, self.sub_ledger_id)
            if self.sub_ledger_kind and self.sub_ledger_id
            else None
        )
        return Line(self.account_id, self.fund_id, self.debit, self.credit, of)

    @classmethod
    def of(cls, line: Line) -> OpeningLine:
        return cls(
            account_id=line.account_id,
            fund_id=line.fund_id,
            debit=line.debit,
            credit=line.credit,
            sub_ledger_kind=line.sub_ledger.kind if line.sub_ledger else None,
            sub_ledger_id=line.sub_ledger.id if line.sub_ledger else None,
        )


class DueInput(ApiModel):
    flat: Label
    due_on: Day
    reference: ShortText | None = Field(default=None, description="Number of the old bill")
    fund: Name
    principal: Money = ZERO
    interest: Money = ZERO
    tax: Money = ZERO


class AdvanceInput(ApiModel):
    flat: Label
    reference: ShortText | None = None
    fund: Name
    amount: Money


class OpeningInput(ApiModel):
    version: Annotated[int, Field(ge=0, description="0 for the first draft")]
    interest_known: bool = Field(
        default=True, description="Whether the old books kept interest apart"
    )
    lines: Annotated[list[OpeningLine], Field(max_length=500)] = Field(
        description="The old trial balance. What all flats owe together is one line for each fund"
    )
    dues: Annotated[list[DueInput], Field(max_length=MAX_ROWS)]
    advances: Annotated[list[AdvanceInput], Field(max_length=MAX_ROWS)]


class AgreementView(ApiModel):
    kind: Literal["dues", "advances"]
    fund_id: uuid.UUID
    fund_name: str
    in_books: Decimal
    by_flat: Decimal
    difference: Decimal


class OpeningProblem(ApiModel):
    field: str
    code: str


class OpeningView(ApiModel):
    version: int
    status: OpeningStatus
    on: date = Field(description="The first day of the books here")
    interest_known: bool
    lines: list[OpeningLine]
    dues: list[DueInput]
    advances: list[AdvanceInput]
    debit: Decimal
    credit: Decimal
    difference: Decimal
    agreements: list[AgreementView]
    problems: list[OpeningProblem]
    prepared_by: str | None
    prepared_by_me: bool
    submitted_at: datetime | None
    decided_by: str | None
    decision_reason: str | None
    entry_id: uuid.UUID | None


class OpeningState(ApiModel):
    opening: OpeningView | None = Field(description="Nothing until somebody saves a draft")


class ReceivableAccountView(ApiModel):
    id: uuid.UUID
    flat: str | None
    party_name: str
    opened_on: date
    owed: Decimal
    advance: Decimal


class ReceivableAccountList(ApiModel):
    items: list[ReceivableAccountView]
    owed: Decimal
    advance: Decimal


class ComponentView(ApiModel):
    kind: ComponentKind
    fund_id: uuid.UUID
    amount: Decimal


class OpenItemView(ApiModel):
    id: uuid.UUID
    reference: str | None
    due_on: date
    original_due_on: date
    interest_known: bool
    total: Decimal
    components: list[ComponentView]


class AdvanceView(ApiModel):
    id: uuid.UUID
    reference: str | None
    fund_id: uuid.UUID
    amount: Decimal


class ReceivableAccountDetail(ReceivableAccountView):
    open_items: list[OpenItemView]
    advances: list[AdvanceView]
