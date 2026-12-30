import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field

from app.core.fields import Day, Label, Money, Reason, ShortText
from app.core.http import ApiModel

Method = Literal["cash", "cheque", "bank_transfer"]
Status = Literal["received", "unidentified", "in_hand", "cleared", "bounced", "cancelled"]


class ShareInput(ApiModel):
    """What part is for whom. Name a member's account, or a flat, whose owner then gets it."""

    account_id: uuid.UUID | None = None
    unit_id: uuid.UUID | None = None
    amount: Money


Shares = Annotated[list[ShareInput], Field(max_length=100)]


class PaymentInput(ApiModel):
    method: Method
    amount: Money
    received_on: Day
    paid_on: Day | None = Field(
        default=None, description="Of a bank transfer: when the bank had it. Stops interest"
    )
    shares: Shares = Field(description="Empty for a bank transfer that nobody recognises")
    payer: ShortText | None = None
    reference: Label | None = Field(
        default=None, description="The number of the cheque, or the bank's reference"
    )
    bank_name: ShortText | None = None
    cheque_date: Day | None = None
    money_account_id: uuid.UUID | None = Field(
        default=None, description="The cash or bank account. A cheque gets one when it clears"
    )
    note: Reason | None = None
    not_the_same: bool = Field(
        default=False, description="The same number was recorded before, and this is another one"
    )


class MatchInput(ApiModel):
    shares: Annotated[list[ShareInput], Field(min_length=1, max_length=100)]


class ClearInput(ApiModel):
    on: Day
    bank_account_id: uuid.UUID


class BounceInput(ApiModel):
    on: Day
    reason: Reason
    charge: bool = Field(default=True, description="Whether the member pays the society's charge")


class ReasonInput(ApiModel):
    reason: Reason


class ReceiptView(ApiModel):
    id: uuid.UUID
    number: str
    receipt_date: date
    account_id: uuid.UUID
    flat: str | None
    member: str
    amount: Decimal
    advance: Decimal = Field(description="The part that was more than what was due")


class PaymentView(ApiModel):
    id: uuid.UUID
    method: Method
    status: Status
    amount: Decimal
    payer: str | None
    reference: str | None
    bank_name: str | None
    cheque_date: date | None
    note: str | None
    money_account_id: uuid.UUID | None
    paid_on: date
    received_on: date
    entered_on: date
    cleared_on: date | None
    bounced_on: date | None
    bounce_reason: str | None
    cancelled_on: date | None
    cancel_reason: str | None
    cancel_asked: bool = Field(description="Somebody asked to cancel it, and nobody has decided")
    cancel_asked_by: str | None
    cancel_asked_by_me: bool
    recorded_by: str | None
    recorded_by_me: bool
    in_bank_on: date | None = Field(description="The day on which a statement of the bank shows it")
    receipts: list[ReceiptView]


class PaymentList(ApiModel):
    items: list[PaymentView]
    next_cursor: str | None = None


class WaitingView(ApiModel):
    in_hand: int
    in_hand_total: Decimal
    unidentified: int
    unidentified_total: Decimal
    to_cancel: int


class ReceiptDetailView(ReceiptView):
    """A receipt as it is printed."""

    method: Method
    status: Status
    payment_total: Decimal
    payer: str | None
    reference: str | None
    bank_name: str | None
    cheque_date: date | None
    paid_on: date
    received_on: date


class ReceiptList(ApiModel):
    items: list[ReceiptDetailView]
    next_cursor: str | None = None
