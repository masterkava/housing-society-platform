"""Money that comes in outside the app, and its receipts."""

import uuid
from collections.abc import Sequence
from typing import Annotated, Any

from fastapi import Depends, Query, Response

from app.core.database import SocietyUnitOfWork
from app.core.events import EnterSociety
from app.core.fields import Cursor, Limit, Search
from app.core.http import (
    PDF_RESPONSE,
    ClockDep,
    IdempotentCommand,
    in_society,
    in_society_steps,
    pdf_response,
    problem_responses,
    society_router,
)
from app.modules.access.public import names_of
from app.modules.payments.api.schemas import (
    BounceInput,
    ClearInput,
    MatchInput,
    PaymentInput,
    PaymentList,
    PaymentView,
    ReasonInput,
    ReceiptDetailView,
    ReceiptList,
    ReceiptView,
    ShareInput,
    WaitingView,
)
from app.modules.payments.application import papers, reading, recording
from app.modules.payments.application.recording import (
    APPROVE_CANCELLATION,
    CONFIRM,
    READ,
    RECORD,
    Bounce,
    NewPayment,
    Share,
)
from app.modules.payments.infrastructure.tables import IncomingPayment
from app.shared.wording import Language

router = society_router("payments")
CONFLICT = problem_responses(409)

Reads = Annotated[SocietyUnitOfWork, in_society(READ)]
Records = Annotated[SocietyUnitOfWork, in_society(RECORD)]
Confirms = Annotated[SocietyUnitOfWork, in_society(CONFIRM)]
ApprovesCancellation = Annotated[SocietyUnitOfWork, in_society(APPROVE_CANCELLATION)]
ReadsOwn = Annotated[SocietyUnitOfWork, in_society(reading.READ_OWN)]
Once = Annotated[IdempotentCommand, Depends()]


def _payments(uow: SocietyUnitOfWork, found: Sequence[reading.PaymentShown]) -> list[PaymentView]:
    names = names_of(
        uow, {who for one in found for who in (one.payment.created_by, one.payment.cancel_asked_by)}
    )
    at_bank = reading.days_at_bank(uow, {one.payment.id for one in found})
    me = uow.context.actor.user_id
    computed = {
        "cancel_asked", "cancel_asked_by", "cancel_asked_by_me", "recorded_by", "recorded_by_me",
        "receipts", "in_bank_on",
    }  # fmt: skip

    def show(one: reading.PaymentShown) -> PaymentView:
        row = one.payment
        values: dict[str, Any] = {
            name: getattr(row, name) for name in PaymentView.model_fields.keys() - computed
        }
        return PaymentView(
            **values,
            cancel_asked=row.cancel_asked_at is not None and row.status != "cancelled",
            cancel_asked_by=names.get(row.cancel_asked_by) if row.cancel_asked_by else None,
            cancel_asked_by_me=row.cancel_asked_by == me,
            recorded_by=names.get(row.created_by) if row.created_by else None,
            recorded_by_me=row.created_by == me,
            in_bank_on=at_bank.get(row.id),
            receipts=[ReceiptView.model_validate(receipt) for receipt in one.receipts],
        )

    return [show(one) for one in found]


def payment_view(uow: SocietyUnitOfWork, row: IncomingPayment) -> PaymentView:
    return _payments(uow, reading.with_receipts(uow, [row]))[0]


def _receipt(found: reading.ReceiptShown) -> ReceiptDetailView:
    of_payment = (
        "method", "status", "payer", "reference", "bank_name", "cheque_date", "paid_on",
        "received_on",
    )  # fmt: skip
    return ReceiptDetailView(
        **ReceiptView.model_validate(found.receipt).model_dump(),
        **{name: getattr(found.payment, name) for name in of_payment},
        payment_total=found.payment.amount,
    )


def shares_of(shares: Sequence[ShareInput]) -> list[Share]:
    return [Share(one.amount, one.account_id, one.unit_id) for one in shares]


@router.get("/payments", operation_id="listPayments", summary="Money received, the latest first")
def get_payments(
    uow: Reads,
    show: Annotated[reading.Show, Query()] = "all",
    search: Search = None,
    account_id: Annotated[uuid.UUID | None, Query()] = None,
    cursor: Cursor = None,
    limit: Limit = 50,
) -> PaymentList:
    page = reading.list_payments(
        uow, show=show, search=search, account_id=account_id, cursor=cursor, limit=limit
    )
    return PaymentList(items=_payments(uow, page.items), next_cursor=page.next_cursor)


@router.get(
    "/payments-waiting",
    operation_id="getPaymentsWaiting",
    summary="Cheques in hand, money that nobody recognised, and requests to cancel",
)
def get_waiting(uow: Reads) -> WaitingView:
    return WaitingView.model_validate(reading.what_waits(uow))


@router.post(
    "/payments",
    operation_id="recordPayment",
    summary="Record money that came in, and give the receipts",
    status_code=201,
    responses=CONFLICT,
)
def post_payment(uow: Records, clock: ClockDep, command: Once, body: PaymentInput) -> PaymentView:
    new = NewPayment(**body.model_dump(exclude={"shares"}), shares=shares_of(body.shares))
    return command.run(
        uow,
        RECORD,
        body,
        PaymentView,
        lambda: payment_view(uow, recording.record_payment(uow, clock, new)),
    )


@router.get("/payments/{payment_id}", operation_id="getPayment", summary="One payment")
def get_payment(uow: Reads, payment_id: uuid.UUID) -> PaymentView:
    return _payments(uow, [reading.read_payment(uow, payment_id)])[0]


@router.post(
    "/payments/{payment_id}/match",
    operation_id="matchPayment",
    summary="Say whose an unidentified payment is, and give the receipts",
    responses=CONFLICT,
)
def post_match(
    uow: Records, clock: ClockDep, payment_id: uuid.UUID, body: MatchInput
) -> PaymentView:
    row = recording.match_payment(uow, clock, payment_id, shares_of(body.shares))
    return payment_view(uow, row)


@router.post(
    "/payments/{payment_id}/clear",
    operation_id="clearCheque",
    summary="The bank has the money of a cheque. Not by the person who took it",
    responses=CONFLICT,
)
def post_clear(
    uow: Confirms, clock: ClockDep, payment_id: uuid.UUID, body: ClearInput
) -> PaymentView:
    row = recording.clear_cheque(uow, clock, payment_id, body.on, body.bank_account_id)
    return payment_view(uow, row)


@router.post(
    "/payments/{payment_id}/bounce",
    operation_id="bounceCheque",
    summary="The bank returned a cheque, so the dues are open again",
    responses=CONFLICT,
)
def post_bounce(
    uow: Confirms, clock: ClockDep, payment_id: uuid.UUID, body: BounceInput
) -> PaymentView:
    row = recording.bounce_cheque(uow, clock, payment_id, Bounce(**body.model_dump()))
    return payment_view(uow, row)


@router.post(
    "/payments/{payment_id}/request-cancel",
    operation_id="requestPaymentCancel",
    summary="Ask to cancel a payment that was recorded by mistake",
    responses=CONFLICT,
)
def post_request_cancel(
    uow: Records, clock: ClockDep, payment_id: uuid.UUID, body: ReasonInput
) -> PaymentView:
    return payment_view(uow, recording.ask_to_cancel(uow, clock, payment_id, body.reason))


@router.post(
    "/payments/{payment_id}/cancel",
    operation_id="cancelPayment",
    summary="Agree to cancel it. Its receipts no longer count",
    responses=CONFLICT,
)
def post_cancel(uow: ApprovesCancellation, clock: ClockDep, payment_id: uuid.UUID) -> PaymentView:
    return payment_view(uow, recording.approve_cancellation(uow, clock, payment_id))


@router.post(
    "/payments/{payment_id}/refuse-cancel",
    operation_id="refusePaymentCancel",
    summary="Refuse to cancel it",
    responses=CONFLICT,
)
def post_refuse_cancel(
    uow: ApprovesCancellation, clock: ClockDep, payment_id: uuid.UUID, body: ReasonInput
) -> PaymentView:
    return payment_view(uow, recording.refuse_cancellation(uow, clock, payment_id, body.reason))


@router.get("/receipts/{receipt_id}", operation_id="getReceipt", summary="A receipt, to print")
def get_receipt(uow: Reads, receipt_id: uuid.UUID) -> ReceiptDetailView:
    return _receipt(reading.read_receipt(uow, receipt_id))


@router.get(
    "/receipts/{receipt_id}/pdf",
    operation_id="getReceiptPdf",
    summary="A receipt as PDF",
    response_class=Response,
    responses=PDF_RESPONSE,
)
def get_receipt_pdf(
    steps: Annotated[EnterSociety, in_society_steps(READ)], receipt_id: uuid.UUID
) -> Response:
    with steps() as uow:
        paper = papers.read_receipt_paper(uow, receipt_id)
    return pdf_response(paper)


@router.get(
    "/my-receipts", operation_id="listMyReceipts", summary="One's own receipts, the latest first"
)
def get_my_receipts(uow: ReadsOwn, cursor: Cursor = None, limit: Limit = 50) -> ReceiptList:
    page = reading.my_receipts(uow, cursor, limit)
    return ReceiptList(items=[_receipt(one) for one in page.items], next_cursor=page.next_cursor)


@router.get(
    "/my-receipts/{receipt_id}", operation_id="getMyReceipt", summary="One of one's receipts"
)
def get_my_receipt(uow: ReadsOwn, receipt_id: uuid.UUID) -> ReceiptDetailView:
    return _receipt(reading.my_receipt(uow, receipt_id))


@router.get(
    "/my-receipts/{receipt_id}/pdf",
    operation_id="getMyReceiptPdf",
    summary="One of one's receipts as PDF",
    response_class=Response,
    responses=PDF_RESPONSE,
)
def get_my_receipt_pdf(
    steps: Annotated[EnterSociety, in_society_steps(reading.READ_OWN)],
    receipt_id: uuid.UUID,
    language: Language = Language.ENGLISH,
) -> Response:
    with steps() as uow:
        paper = papers.my_receipt_paper(uow, receipt_id, language)
    return pdf_response(paper)
