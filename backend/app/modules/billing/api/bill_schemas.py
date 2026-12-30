import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field

from app.core.fields import Day, Money, Name, Reason, Version
from app.core.http import ApiModel
from app.modules.accounting.public import ZERO
from app.modules.billing.api.schemas import ReceivableAccountView
from app.modules.billing.domain.charges import AppliesTo, Per, Purpose, Rule
from app.modules.billing.domain.settling import Order
from app.modules.billing.domain.tax import GstMethod

Months = Annotated[int, Field(ge=1, le=12)]
Days = Annotated[int, Field(ge=0, le=120)]
Percent = Annotated[Decimal, Field(ge=0, le=100, max_digits=9, decimal_places=6)]
Note = Annotated[str, Field(min_length=1, max_length=1000)]

# Policy


class PolicyInput(ApiModel):
    starts_on: Day
    months: Literal[1, 2, 3, 6, 12] = Field(description="How many months one bill covers")
    due_days: Days = Field(description="From the date of the bill")
    grace_days: Days = Field(description="After the due date, before interest begins")
    interest_percent: Percent = Field(description="A year. 0 for no interest")
    settling_order: Order = Order.PRINCIPAL_FIRST
    round_to_rupee: bool = False
    gst_method: GstMethod | None = Field(
        default=None,
        description="Left out if the society is not registered. `whole` taxes everything once a"
        " flat is above the monthly limit, `excess` only what is above it",
    )
    bounce_charge: Money = ZERO
    payment_note: Note | None = Field(default=None, description="How to pay, on every bill")
    decision: Reason = Field(description="Which meeting decided it")


class PolicyView(ApiModel):
    id: uuid.UUID
    number: int
    starts_on: date
    months: int
    due_days: int
    grace_days: int
    interest_percent: Decimal
    settling_order: Order
    round_to_rupee: bool
    gst_method: GstMethod | None
    bounce_charge: Decimal
    payment_note: str | None
    decision: str
    created_at: datetime


class PolicyList(ApiModel):
    items: list[PolicyView]
    interest_cap_percent: Decimal | None = Field(description="The most that the state allows")


# Charges


class ChargeHeadInput(ApiModel):
    name: Name
    purpose: Purpose
    fund_id: uuid.UUID
    income_account_id: uuid.UUID | None = Field(
        default=None, description="Needed unless contributions go straight to the fund"
    )
    bears_interest: bool = True
    counts_for_gst: bool = True
    position: Annotated[int, Field(ge=0, le=1000)] = 0
    active: bool = True


class ChargeHeadUpdate(ChargeHeadInput):
    version: Version


class ChargePriceInput(ApiModel):
    starts_on: Day
    ends_on: Day | None = Field(default=None, description="For a levy that is for some months only")
    per: Per
    rule: Rule
    applies_to: AppliesTo = AppliesTo()
    decision: Reason = Field(description="Which meeting decided it")
    accepted: Annotated[list[str], Field(max_length=10)] = Field(
        default=[], description="State rules that somebody has read the warning about"
    )


class ChargePriceView(ApiModel):
    id: uuid.UUID
    starts_on: date
    ends_on: date | None
    per: Per
    rule: Rule
    applies_to: AppliesTo
    decision: str
    accepted: list[str]
    created_at: datetime


class ChargeHeadView(ApiModel):
    id: uuid.UUID
    version: int
    name: str
    purpose: Purpose
    fund_id: uuid.UUID
    income_account_id: uuid.UUID | None
    bears_interest: bool
    counts_for_gst: bool
    position: int
    active: bool
    prices: list[ChargePriceView] = Field(description="The latest first")


class ChargeHeadList(ApiModel):
    items: list[ChargeHeadView]


class PreviewInput(ChargePriceInput):
    months: Months = 1


class PreviewLineView(ApiModel):
    unit_id: uuid.UUID
    flat: str
    amount: Decimal | None
    problem: str | None
    inputs: dict[str, str | None]


class PreviewView(ApiModel):
    lines: list[PreviewLineView]
    total: Decimal
    departures: list[str] = Field(description="State rules that it breaks or may break")


class ReadingInput(ApiModel):
    unit_id: uuid.UUID
    quantity: Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=3)]


class ReadingsInput(ApiModel):
    starts_on: Day
    readings: Annotated[list[ReadingInput], Field(min_length=1, max_length=5000)]


class ReadingView(ApiModel):
    unit_id: uuid.UUID
    flat: str
    quantity: Decimal | None


class ReadingList(ApiModel):
    items: list[ReadingView]


# Bill runs

RunKind = Literal["regular", "supplementary"]


class RunChoices(ApiModel):
    bill_date: Day
    due_on: Day | None = Field(default=None, description="As the society bills, if left out")
    head_ids: Annotated[list[uuid.UUID], Field(max_length=100)] = Field(
        default=[], description="Empty for every charge"
    )
    left_out: Annotated[list[uuid.UUID], Field(max_length=5000)] = Field(
        default=[], description="Flats that are not billed now"
    )
    reason: Reason | None = Field(default=None, description="Needed for a supplementary bill")


class RunInput(RunChoices):
    kind: RunKind = "regular"
    starts_on: Day = Field(description="The first day of a month")
    months: Months | None = Field(default=None, description="As the society bills, if left out")


class RunUpdate(RunChoices):
    version: Version


class RunView(ApiModel):
    id: uuid.UUID
    version: int
    kind: RunKind
    status: Literal["draft", "submitted", "issuing", "issued", "withdrawn"]
    starts_on: date
    months: int
    bill_date: date
    due_on: date
    head_ids: list[uuid.UUID]
    left_out: list[uuid.UUID]
    reason: str | None
    problem: str | None = Field(description="Why issuing stopped")
    bills: int
    problems: int = Field(description="Flats that cannot be billed yet")
    charges: Decimal
    interest: Decimal
    tax: Decimal
    total: Decimal
    issued: int
    issued_total: Decimal
    prepared_by: str | None
    prepared_by_me: bool
    decided_by: str | None
    decision_reason: str | None


class RunList(ApiModel):
    items: list[RunView]


class RunProblem(ApiModel):
    code: str
    charge: str | None


class RunLineView(ApiModel):
    name: str
    amount: Decimal
    inputs: dict[str, str | None]


class RunItemView(ApiModel):
    unit_id: uuid.UUID
    flat: str
    party_name: str | None
    lines: list[RunLineView]
    charges: Decimal
    interest: Decimal
    tax: Decimal
    total: Decimal
    previous: Decimal | None = Field(description="The charges of the last regular bill")
    problems: list[RunProblem]
    left_out: bool
    invoice_id: uuid.UUID | None


class RunDetail(RunView):
    items: list[RunItemView]


# Bills and notes


class InvoiceView(ApiModel):
    id: uuid.UUID
    number: str
    kind: Literal["regular", "supplementary", "replacement"]
    flat: str
    billed_to: str
    starts_on: date
    ends_on: date
    bill_date: date
    due_on: date
    total: Decimal
    state: Literal["unpaid", "part_paid", "paid", "cancelled"]
    unpaid: Decimal


class InvoiceList(ApiModel):
    items: list[InvoiceView]
    next_cursor: str | None


LineKind = Literal["charge", "interest", "tax", "rounding"]


class InvoiceLineView(ApiModel):
    kind: LineKind
    name: str
    amount: Decimal
    inputs: dict[str, str | None] = Field(description="How the amount came about")


class InterestView(ApiModel):
    reference: str | None = Field(description="The overdue bill")
    since: date
    until: date = Field(description="The last day")
    days: int
    principal: Decimal
    percent: Decimal
    amount: Decimal


class InvoiceDetailView(InvoiceView):
    account_id: uuid.UUID
    replaces_id: uuid.UUID | None
    brought_forward: Decimal = Field(description="Owed before it. Below zero: paid in advance")
    payable: Decimal = Field(description="This bill and what was owed before it, at least 0")
    payment_note: str | None
    lines: list[InvoiceLineView]
    interest: list[InterestView]


class NoteLineView(ApiModel):
    kind: LineKind
    name: str
    amount: Decimal


NoteCause = Literal[
    "waiver", "correction", "cancellation", "late_information", "charge", "bounce", "tax"
]


class NoteView(ApiModel):
    id: uuid.UUID
    account_id: uuid.UUID
    number: str
    kind: Literal["credit_note", "debit_note"]
    cause: NoteCause
    reason: str
    note_date: date
    total: Decimal
    lines: list[NoteLineView]


# Statement and ageing


class StatementRowView(ApiModel):
    on: date
    kind: Literal[
        "opening",
        "invoice",
        "debit_note",
        "transfer",
        "opening_advance",
        "receipt",
        "receipt_reversed",
        "credit_note",
        "write_off",
        "transfer_out",
    ]
    source_id: uuid.UUID
    reference: str | None
    amount: Decimal = Field(description="Above zero it adds to what is owed")
    balance: Decimal


class StatementView(ApiModel):
    account: ReceivableAccountView
    start: date
    end: date
    opening: Decimal
    rows: list[StatementRowView]
    closing: Decimal


class AgeingRowView(ApiModel):
    account_id: uuid.UUID
    flat: str | None
    party_name: str
    former: bool = Field(description="No longer the owner")
    amounts: list[Decimal]
    total: Decimal


class AgeingView(ApiModel):
    as_of: date
    rows: list[AgeingRowView]
    totals: list[Decimal] = Field(
        description="Not due yet, then up to 30, 60 and 90 days late, then later"
    )
    total: Decimal


# GST


class GstFigures(ApiModel):
    """A credit note lowers each of these."""

    taxable: Decimal
    exempt: Decimal = Field(description="Counted for the monthly limit, and not taxed")
    central: Decimal
    state: Decimal
    integrated: Decimal
    tax: Decimal


class GstDocumentView(GstFigures):
    kind: Literal["invoice", "debit_note", "credit_note"]
    document_id: uuid.UUID
    number: str
    on: date
    flat: str | None
    party_name: str
    service_code: str
    rate: Decimal


class GstMonthView(GstFigures):
    month: date = Field(description="Its first day")


class GstChargedView(ApiModel):
    start: date
    end: date
    months: list[GstMonthView]
    documents: list[GstDocumentView]
    total: GstFigures


# Corrections


class ComponentAmount(ApiModel):
    component_id: uuid.UUID
    amount: Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=2)]


Amounts = Annotated[list[ComponentAmount], Field(max_length=500)]


class AdjustmentInput(ApiModel):
    """What has to be filled in depends on `kind`."""

    kind: Literal["credit_note", "debit_note", "write_off", "transfer"]
    account_id: uuid.UUID
    on: Day = Field(description="The date in the books")
    reason: Reason
    item_id: uuid.UUID | None = Field(default=None, description="Credit note: what it corrects")
    cause: Literal["waiver", "correction", "cancellation"] | None = Field(
        default=None,
        description="Credit note. A waiver counts from its date, the others as if it had never"
        " been owed. A cancelled bill can be made again",
    )
    amounts: Amounts = Field(default=[], description="Credit note and write-off")
    head_id: uuid.UUID | None = Field(default=None, description="Debit note")
    amount: Money = ZERO
    due_on: Day | None = Field(default=None, description="Debit note")
    item_ids: Annotated[list[uuid.UUID], Field(max_length=500)] = Field(
        default=[], description="Transfer to the present owner: which dues"
    )


class AdjustmentView(ApiModel):
    id: uuid.UUID
    kind: Literal["credit_note", "debit_note", "write_off", "transfer"]
    cause: Literal["waiver", "correction", "cancellation"] | None
    status: Literal["submitted", "approved", "posted", "rejected", "withdrawn"]
    account_id: uuid.UUID
    flat: str | None
    party_name: str
    on: date
    total: Decimal
    reason: str
    prepared_by: str | None
    prepared_by_me: bool
    decided_by: str | None
    decided_by_me: bool
    seconded_by: str | None
    decision_reason: str | None
    note_id: uuid.UUID | None


class AdjustmentList(ApiModel):
    items: list[AdjustmentView]
    next_cursor: str | None


# Own


class MyDueView(ApiModel):
    reference: str | None
    source: Literal["opening", "invoice", "debit_note", "transfer"]
    source_id: uuid.UUID
    due_on: date
    total: Decimal
    unpaid: Decimal


class MyAccountView(ReceivableAccountView):
    dues: list[MyDueView]
    invoices: list[InvoiceView]


class MyDues(ApiModel):
    items: list[MyAccountView]
