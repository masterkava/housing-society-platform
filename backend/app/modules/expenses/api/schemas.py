import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field

from app.core.fields import Day, Label, Money, Name, Reason, ShortText, Version
from app.core.http import ApiModel

Method = Literal["cash", "cheque", "bank_transfer"]
SecondReason = Literal["above_limit", "restricted_fund", "over_budget"]
GstRate = Annotated[Decimal, Field(ge=0, le=40, max_digits=5, decimal_places=2)]


class ReasonInput(ApiModel):
    reason: Reason


class CancelInput(ApiModel):
    on: Day = Field(description="When it was taken back, for example when the bank returned it")
    reason: Reason


# What forms offer


class Choice(ApiModel):
    id: uuid.UUID
    code: str | None = None
    name: str


class FundChoice(ApiModel):
    id: uuid.UUID
    name: str
    general: bool
    restricted: bool
    direct: bool = Field(description="Spending goes to its balance, so no account is chosen")


class RuleChoice(ApiModel):
    key: str
    name: str
    section: str
    rate_individual: Decimal
    rate_others: Decimal
    one_bill: Decimal | None = Field(description="No tax up to this much in one bill")
    year: Decimal | None = Field(description="No tax up to this much in the year")


class ChoicesView(ApiModel):
    expenses: list[Choice]
    assets: list[Choice]
    funds: list[FundChoice]
    cash: list[Choice]
    banks: list[Choice]
    buildings: list[Choice]
    tds_rules: list[RuleChoice]


# Rules about approval


class SpendingPolicyInput(ApiModel):
    second_above: Money | None = None
    alone_up_to: Money | None = None
    restricted_second: bool = True
    over_budget: Literal["warn", "second"] = "warn"
    decision: Reason


class ProposedPolicy(SpendingPolicyInput):
    id: uuid.UUID
    proposed_by: str | None
    proposed_by_me: bool


class SpendingPolicyView(ApiModel):
    second_above: Decimal | None = Field(description="Above this a second office agrees")
    alone_up_to: Decimal | None = Field(description="Up to this one person is enough")
    restricted_second: bool
    over_budget: Literal["warn", "second"]
    decision: str | None = Field(description="Empty: the society has decided nothing yet")
    proposed: ProposedPolicy | None


# Vendors


class VendorFields(ApiModel):
    kind: Literal["business", "claimant"] = "business"
    individual: bool = Field(default=False, description="A person or family: a lower rate of tax")
    gstin: Label | None = None
    pan: Label | None = None
    tds_rule: Label | None = None
    payment_days: Annotated[int, Field(ge=0, le=365)] = 15


class VendorInput(VendorFields):
    party_id: uuid.UUID | None = Field(default=None, description="Somebody of the register")
    name: Name | None = Field(default=None, description="Or somebody new")


class VendorUpdate(VendorFields):
    version: Version
    active: bool = True
    keep_pan: bool = Field(default=True, description="Without a new PAN, the old one stays")


class VendorView(ApiModel):
    id: uuid.UUID
    version: int
    party_id: uuid.UUID
    name: str
    kind: Literal["business", "claimant"]
    individual: bool
    gstin: str | None
    pan_end: str | None = Field(description="Its last four characters")
    tds_rule: str | None
    payment_days: int
    active: bool
    owed: Decimal
    held_back: Decimal
    advance: Decimal


class VendorList(ApiModel):
    items: list[VendorView]


class BankInput(ApiModel):
    holder: Name
    account: Label
    ifsc: Label


class BankDecision(ApiModel):
    how: Reason = Field(description="How the vendor confirmed it, other than by the same message")


class BankView(ApiModel):
    id: uuid.UUID
    holder: str
    account: str
    ifsc: str
    status: Literal["proposed", "approved", "refused"]
    confirmed_how: str | None
    proposed_by: str | None
    proposed_by_me: bool


class BankState(ApiModel):
    approved: BankView | None
    proposed: BankView | None


# Bills


class BillLineInput(ApiModel):
    account_id: uuid.UUID | None = Field(
        default=None, description="Not needed for a fund that is spent directly"
    )
    fund_id: uuid.UUID
    amount: Money = Field(description="Before tax")
    gst_rate: GstRate = Decimal(0)
    claim_gst: bool = False
    description: ShortText | None = None
    cost_centre_id: uuid.UUID | None = None


class BillInput(ApiModel):
    vendor_id: uuid.UUID
    against_id: uuid.UUID | None = Field(default=None, description="Of a credit note: the bill")
    their_number: Label
    invoice_date: Day
    due_on: Day | None = None
    narration: ShortText
    lines: Annotated[list[BillLineInput], Field(max_length=50)]
    total: Money = Field(description="As it is written on the bill")
    reverse_charge: bool = False
    between_states: bool = False
    tds_rule: Label | None = None
    tds_earlier: Money = Decimal(0)
    retention: Money = Decimal(0)
    retention_due_on: Day | None = None
    resolution: ShortText | None = Field(
        default=None, description="The decision that allows spending from a restricted fund"
    )
    file_id: uuid.UUID | None = Field(
        default=None, description="The bill as a picture or PDF, uploaded by the same person"
    )


class BillPreviewInput(BillInput):
    bill_id: uuid.UUID | None = None


class BillUpdate(BillInput):
    version: Version


class BillProblem(ApiModel):
    field: str
    code: str


class BillWarning(ApiModel):
    code: Literal[
        "advance_used", "over_budget", "tds_expected", "tds_not_needed", "tds_earlier", "no_pan"
    ]
    amount: Decimal | None
    name: str | None


class FiguresView(ApiModel):
    taxable: Decimal
    gst: Decimal
    rounding: Decimal
    total: Decimal
    tds_base: Decimal
    tds: Decimal
    retention: Decimal
    advance_used: Decimal
    payable: Decimal


class BillPreview(ApiModel):
    figures: FiguresView | None
    second_reasons: list[SecondReason]
    warnings: list[BillWarning]
    problems: list[BillProblem]


class BillLineView(ApiModel):
    account_id: uuid.UUID
    account: str
    fund_id: uuid.UUID
    fund: str
    amount: Decimal
    gst_rate: Decimal
    gst: Decimal
    claim_gst: bool
    description: str | None
    cost_centre_id: uuid.UUID | None


BillStatus = Literal["draft", "submitted", "seconding", "posted", "withdrawn", "cancelled"]


class BillSummary(ApiModel):
    id: uuid.UUID
    kind: Literal["invoice", "credit_note"]
    status: BillStatus
    number: str | None
    vendor_id: uuid.UUID
    vendor: str
    their_number: str
    invoice_date: date
    due_on: date
    narration: str
    total: Decimal
    unpaid: Decimal
    cancel_asked: bool


class BillLink(ApiModel):
    url: str
    expires_at: datetime


class BillList(ApiModel):
    items: list[BillSummary]
    next_cursor: str | None = None


class DecidedView(ApiModel):
    """Who did what, for a bill and for a payment."""

    prepared_by: str | None
    prepared_by_me: bool
    approved_by: str | None
    approved_by_me: bool
    seconded_by: str | None
    second_reasons: list[SecondReason]
    alone: bool = Field(description="One person prepared and approved it")
    decision_reason: str | None
    cancel_asked: bool
    cancel_asked_by: str | None
    cancel_asked_by_me: bool
    cancel_reason: str | None
    cancel_on: date | None


class BillView(BillSummary, DecidedView):
    version: int
    against_id: uuid.UUID | None
    lines: list[BillLineView]
    reverse_charge: bool
    between_states: bool
    tds_rule: str | None
    tds_earlier: Decimal
    retention: Decimal
    retention_due_on: date | None
    resolution: str | None
    file_id: uuid.UUID | None
    file_name: str | None
    entered_on: date | None
    entry_id: uuid.UUID | None
    gst: Decimal | None
    taxable: Decimal | None
    tds: Decimal | None
    advance_used: Decimal | None
    payable: Decimal | None
    now: BillPreview | None = Field(description="What it would come to now, until it is posted")


# Payments


class PayableView(ApiModel):
    id: uuid.UUID
    vendor_id: uuid.UUID
    vendor: str
    side: Literal["payable", "retention"]
    source: Literal["opening", "invoice", "payment"]
    document_id: uuid.UUID
    reference: str | None
    fund_id: uuid.UUID
    fund: str
    due_on: date
    amount: Decimal
    unpaid: Decimal
    free: Decimal = Field(description="What no other payment has asked for")


class PayableList(ApiModel):
    items: list[PayableView]


class PayItem(ApiModel):
    item_id: uuid.UUID
    amount: Money


class VendorPaymentInput(ApiModel):
    kind: Literal["bills", "advance", "tax"]
    method: Method
    money_account_id: uuid.UUID
    purpose: ShortText
    vendor_id: uuid.UUID | None = None
    items: Annotated[list[PayItem], Field(max_length=200, default_factory=list)]
    fund_id: uuid.UUID | None = None
    amount: Money | None = None
    tds_rule: Label | None = None
    withholding_ids: Annotated[list[uuid.UUID], Field(max_length=500, default_factory=list)]


class PaidInput(ApiModel):
    paid_on: Day
    reference: Label | None = Field(
        default=None, description="Of the cheque, the transfer or the tax challan"
    )


VoucherStatus = Literal[
    "submitted", "seconding", "approved", "paid", "refused", "withdrawn", "cancelled"
]


class VendorPaymentSummary(ApiModel):
    id: uuid.UUID
    kind: Literal["bills", "advance", "tax"]
    status: VoucherStatus
    number: str | None
    vendor_id: uuid.UUID | None
    vendor: str | None
    method: Method
    purpose: str
    amount: Decimal
    tds: Decimal
    net: Decimal = Field(description="The money that leaves")
    paid_on: date | None
    reference: str | None
    cancel_asked: bool


class VendorPaymentList(ApiModel):
    items: list[VendorPaymentSummary]
    next_cursor: str | None = None


class SettlesView(ApiModel):
    label: str | None
    side: Literal["payable", "retention", "tax"]
    fund: str | None
    amount: Decimal
    document_id: uuid.UUID


class VendorPaymentView(VendorPaymentSummary, DecidedView):
    money_account: str
    fund: str | None
    tds_rule: str | None
    entered_on: date | None
    entry_id: uuid.UUID | None
    settles: list[SettlesView]


# Budget


class BudgetLineInput(ApiModel):
    account_id: uuid.UUID | None = None
    fund_id: uuid.UUID
    amount: Money


class BudgetInput(ApiModel):
    year_id: uuid.UUID
    version: Annotated[int, Field(ge=0, description="0 for a new draft")]
    lines: Annotated[list[BudgetLineInput], Field(max_length=300)]
    decision: ShortText | None = None


class BudgetDraft(ApiModel):
    id: uuid.UUID
    version: int
    status: Literal["draft", "submitted"]
    lines: list[BudgetLineInput]
    decision: str | None
    prepared_by: str | None
    prepared_by_me: bool
    decision_reason: str | None


class BudgetRowView(ApiModel):
    account_id: uuid.UUID
    fund_id: uuid.UUID
    code: str
    name: str
    fund: str
    income: bool
    planned: Decimal
    actual: Decimal
    waiting: Decimal = Field(description="Bills that nobody has approved yet")
    left: Decimal


class BudgetView(ApiModel):
    year_id: uuid.UUID
    decision: str | None = Field(description="Empty: no budget is approved for this year")
    rows: list[BudgetRowView]
    draft: BudgetDraft | None


# Registers


class ExpensesWaiting(ApiModel):
    bills: int
    bills_second: int
    payments: int
    payments_second: int
    to_pay: int
    to_cancel: int
    owed: Decimal
    overdue: Decimal
    tax_to_pay: Decimal


class VendorAgeingRow(ApiModel):
    vendor_id: uuid.UUID
    name: str
    amounts: list[Decimal] = Field(description="Not yet due, 1-30, 31-60, 61-90, and later")
    owed: Decimal
    held_back: Decimal
    advance: Decimal


class VendorAgeing(ApiModel):
    as_of: date
    rows: list[VendorAgeingRow]
    totals: VendorAgeingRow
    owed_in_books: Decimal
    held_back_in_books: Decimal
    advance_in_books: Decimal


class TdsRow(ApiModel):
    id: uuid.UUID
    vendor: str
    pan: str | None
    section: str
    rule: str
    document: str | None
    base: Decimal
    rate: Decimal
    amount: Decimal
    withheld_on: date
    due_on: date = Field(description="Ordinarily the last day to pay it to the government")
    waiting: bool = Field(description="A payment for it is prepared")
    deposited_on: date | None
    challan: str | None


class TdsRegister(ApiModel):
    items: list[TdsRow]
    total: Decimal


class GstPurchaseRow(ApiModel):
    bill_id: uuid.UUID
    kind: Literal["invoice", "credit_note"]
    vendor: str
    gstin: str | None
    their_number: str
    invoice_date: date
    reverse_charge: bool
    rate: Decimal
    taxable: Decimal
    central: Decimal
    state: Decimal
    integrated: Decimal
    claimed: Decimal


class GstPurchases(ApiModel):
    items: list[GstPurchaseRow]
    taxable: Decimal
    tax: Decimal
    claimed: Decimal


class DoneView(ApiModel):
    id: uuid.UUID
    status: Literal["draft", "submitted", "approved", "replaced", "withdrawn"]
