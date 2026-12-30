"""Vendors, their bills, payments, budgets and the registers of tax."""

import uuid
from collections.abc import Sequence
from decimal import Decimal
from typing import Annotated

from fastapi import Depends, Query

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.fields import Cursor, Day, Limit, Search
from app.core.http import (
    ClockDep,
    IdempotentCommand,
    in_society,
    problem_responses,
    society_router,
)
from app.modules.access.public import VaultDep
from app.modules.accounting.public import Books
from app.modules.documents.public import FilesDep, link_to
from app.modules.expenses.api import views
from app.modules.expenses.api.schemas import (
    BankDecision,
    BankInput,
    BankState,
    BillInput,
    BillLink,
    BillList,
    BillPreview,
    BillPreviewInput,
    BillUpdate,
    BillView,
    BudgetDraft,
    BudgetInput,
    BudgetView,
    CancelInput,
    ChoicesView,
    DoneView,
    ExpensesWaiting,
    GstPurchaseRow,
    GstPurchases,
    PaidInput,
    PayableList,
    PayableView,
    ReasonInput,
    SpendingPolicyInput,
    SpendingPolicyView,
    TdsRegister,
    TdsRow,
    VendorAgeing,
    VendorFields,
    VendorInput,
    VendorList,
    VendorPaymentInput,
    VendorPaymentList,
    VendorPaymentView,
    VendorUpdate,
    VendorView,
)
from app.modules.expenses.application import bills, budgets, payments, policy, registers, vendors
from app.modules.expenses.application.common import (
    APPROVE,
    APPROVE_BANK,
    APPROVE_BUDGET,
    APPROVE_PAYMENT,
    APPROVE_POLICY,
    MANAGE_VENDORS,
    PREPARE,
    PREPARE_BUDGET,
    PREPARE_PAYMENT,
    PROPOSE_POLICY,
    READ,
    READ_PAYMENTS,
    SECOND,
    SECOND_PAYMENT,
    refuse,
    today,
)
from app.modules.expenses.domain.withholding import rules_on
from app.modules.expenses.infrastructure.tables import Budget, PaymentVoucher, VendorInvoice
from app.modules.identity.public import ContactVault

router = society_router("expenses")
CONFLICT = problem_responses(409)
ZERO = Decimal("0.00")

Reads = Annotated[SocietyUnitOfWork, in_society(READ)]
Prepares = Annotated[SocietyUnitOfWork, in_society(PREPARE)]
Approves = Annotated[SocietyUnitOfWork, in_society(APPROVE)]
Seconds = Annotated[SocietyUnitOfWork, in_society(SECOND)]
ManagesVendors = Annotated[SocietyUnitOfWork, in_society(MANAGE_VENDORS)]
ApprovesBank = Annotated[SocietyUnitOfWork, in_society(APPROVE_BANK)]
ReadsPayments = Annotated[SocietyUnitOfWork, in_society(READ_PAYMENTS)]
PreparesPayments = Annotated[SocietyUnitOfWork, in_society(PREPARE_PAYMENT)]
ApprovesPayments = Annotated[SocietyUnitOfWork, in_society(APPROVE_PAYMENT)]
SecondsPayments = Annotated[SocietyUnitOfWork, in_society(SECOND_PAYMENT)]
PreparesBudget = Annotated[SocietyUnitOfWork, in_society(PREPARE_BUDGET)]
ApprovesBudget = Annotated[SocietyUnitOfWork, in_society(APPROVE_BUDGET)]
ProposesPolicy = Annotated[SocietyUnitOfWork, in_society(PROPOSE_POLICY)]
ApprovesPolicy = Annotated[SocietyUnitOfWork, in_society(APPROVE_POLICY)]
Once = Annotated[IdempotentCommand, Depends()]


# From requests, and to answers


def _choices(uow: SocietyUnitOfWork, clock: Clock) -> ChoicesView:
    uow.authorise(READ)
    return views.choices(uow, rules_on(today(clock)).values())


def _propose(uow: SocietyUnitOfWork, clock: Clock, body: SpendingPolicyInput) -> SpendingPolicyView:
    rules = policy.Rules(**body.model_dump(exclude={"decision"}))
    policy.propose_policy(uow, clock, rules, body.decision)
    return views.policy_view(uow, policy.read_policy(uow))


def _decide_policy(
    uow: SocietyUnitOfWork, clock: Clock, policy_id: uuid.UUID, reason: str | None
) -> SpendingPolicyView:
    """A refusal has a reason."""
    policy.decide_policy(uow, clock, policy_id, approve=reason is None, reason=reason)
    return views.policy_view(uow, policy.read_policy(uow))


def _vendor(body: VendorFields, *, active: bool = True) -> vendors.VendorDetails:
    return vendors.VendorDetails(
        body.kind,
        body.individual,
        body.gstin,
        body.pan,
        body.tds_rule,
        body.payment_days,
        active,
    )


def _add_vendor(
    uow: SocietyUnitOfWork, clock: Clock, vault: ContactVault, body: VendorInput
) -> VendorView:
    who = body.party_id or body.name
    if who is None or (body.party_id and body.name):
        raise refuse("body.name", "choose_or_name", "Choose somebody, or enter a new name")
    return views.vendor_view(vault, vendors.add_vendor(uow, clock, vault, who, _vendor(body)))


def _bank(uow: SocietyUnitOfWork, vault: ContactVault, vendor_id: uuid.UUID) -> BankState:
    vendors.read_vendor(uow, vendor_id)
    return views.bank_state(uow, vault, vendor_id)


def _propose_bank(
    uow: SocietyUnitOfWork,
    clock: Clock,
    vault: ContactVault,
    vendor_id: uuid.UUID,
    body: BankInput,
) -> BankState:
    vendors.propose_bank(uow, clock, vault, vendor_id, body.holder, body.account, body.ifsc)
    return views.bank_state(uow, vault, vendor_id)


def _decide_bank(
    uow: SocietyUnitOfWork,
    clock: Clock,
    vault: ContactVault,
    bank_id: uuid.UUID,
    how: str,
    *,
    approve: bool,
) -> BankState:
    row = vendors.decide_bank(uow, clock, bank_id, approve=approve, how=how)
    return views.bank_state(uow, vault, row.vendor_id)


def _bill(body: BillInput) -> bills.BillDetails:
    values = body.model_dump(exclude={"lines", "version", "bill_id"})
    return bills.BillDetails(
        **values, lines=[bills.LineInput(**one.model_dump()) for one in body.lines]
    )


def _shown(uow: SocietyUnitOfWork, clock: Clock, row: VendorInvoice) -> BillView:
    return views.bill_view(uow, bills.read_bill(uow, clock, row.id))


def _payment(body: VendorPaymentInput) -> payments.PaymentDetails:
    wanted = {one.item_id: one.amount for one in body.items}
    if len(wanted) != len(body.items):
        raise refuse("body.items", "repeated", "Choose each once")
    values = body.model_dump(exclude={"items"})
    return payments.PaymentDetails(**values, items=wanted)


def _paid(uow: SocietyUnitOfWork, row: PaymentVoucher) -> VendorPaymentView:
    return views.payment_view(uow, row.id)


def _save_budget(uow: SocietyUnitOfWork, clock: Clock, body: BudgetInput) -> BudgetDraft:
    lines = [budgets.BudgetLine(one.account_id, one.fund_id, one.amount) for one in body.lines]
    row = budgets.save_budget(uow, clock, body.year_id, lines, body.decision, body.version)
    return views.budget_draft(uow, row)


def _done(row: Budget) -> DoneView:
    return DoneView(id=row.id, status=row.status)


def _tds(
    uow: SocietyUnitOfWork, vault: ContactVault, found: Sequence[registers.TaxRow]
) -> TdsRegister:
    """Returns need the whole account number, so whoever pays the tax sees it."""
    whole = uow.may(PREPARE_PAYMENT) or uow.may(APPROVE_PAYMENT)
    rows = []
    for one in found:
        pan = vault.reveal(one.vendor.pan_encrypted) if one.vendor.pan_encrypted else None
        rows.append(
            TdsRow(
                id=one.tax.id,
                vendor=one.name,
                pan=pan if whole or pan is None else f"••••••{pan[-4:]}",
                section=one.tax.section,
                rule=one.tax.rule,
                document=one.document,
                base=one.tax.base,
                rate=one.tax.rate,
                amount=one.tax.amount,
                withheld_on=one.tax.withheld_on,
                due_on=one.due_on,
                waiting=one.waiting,
                deposited_on=one.tax.deposited_on,
                challan=one.challan,
            )
        )
    return TdsRegister(items=rows, total=sum((one.amount for one in rows), ZERO))


def _gst(found: Sequence[registers.GstRow]) -> GstPurchases:
    rows = [
        GstPurchaseRow(
            bill_id=one.bill.id,
            kind=one.bill.kind,
            vendor=one.name,
            gstin=one.vendor.gstin,
            their_number=one.bill.their_number,
            invoice_date=one.bill.invoice_date,
            reverse_charge=one.bill.reverse_charge,
            rate=one.rate,
            taxable=one.taxable,
            central=one.central,
            state=one.state,
            integrated=one.integrated,
            claimed=one.claimed,
        )
        for one in found
    ]
    return GstPurchases(
        items=rows,
        taxable=sum((one.taxable for one in rows), ZERO),
        tax=sum((one.central + one.state + one.integrated for one in rows), ZERO),
        claimed=sum((one.claimed for one in rows), ZERO),
    )


# Routes


@router.get(
    "/expense-choices",
    operation_id="getExpenseChoices",
    summary="What the forms of this module offer",
)
def get_expense_choices(
    uow: Reads,
    clock: ClockDep,
) -> ChoicesView:
    return _choices(uow, clock)


@router.get(
    "/expenses-waiting",
    operation_id="getExpensesWaiting",
    summary="What waits for somebody, and what is owed",
)
def get_expenses_waiting(
    uow: Reads,
    clock: ClockDep,
) -> ExpensesWaiting:
    return ExpensesWaiting.model_validate(registers.what_waits(uow, today(clock)))


# Rules about approval


@router.get(
    "/expense-policy",
    operation_id="getExpensePolicy",
    summary="How the society approves spending",
)
def get_expense_policy(
    uow: Reads,
) -> SpendingPolicyView:
    return views.policy_view(uow, policy.read_policy(uow))


@router.post(
    "/expense-policies",
    operation_id="proposeExpensePolicy",
    summary="Propose other rules. Another office decides",
    status_code=201,
    responses=CONFLICT,
)
def propose_expense_policy(
    uow: ProposesPolicy,
    clock: ClockDep,
    body: SpendingPolicyInput,
) -> SpendingPolicyView:
    return _propose(uow, clock, body)


@router.post(
    "/expense-policies/{policy_id}/approve",
    operation_id="approveExpensePolicy",
    summary="Agree to the proposed rules",
    responses=CONFLICT,
)
def approve_expense_policy(
    uow: ApprovesPolicy,
    clock: ClockDep,
    policy_id: uuid.UUID,
) -> SpendingPolicyView:
    return _decide_policy(uow, clock, policy_id, None)


@router.post(
    "/expense-policies/{policy_id}/refuse",
    operation_id="refuseExpensePolicy",
    summary="Refuse the proposed rules",
    responses=CONFLICT,
)
def refuse_expense_policy(
    uow: ApprovesPolicy,
    clock: ClockDep,
    policy_id: uuid.UUID,
    body: ReasonInput,
) -> SpendingPolicyView:
    return _decide_policy(uow, clock, policy_id, body.reason)


# Vendors


@router.get(
    "/vendors",
    operation_id="listVendors",
    summary="Vendors by name, and what is owed to each",
)
def list_vendors(
    uow: Reads,
    vault: VaultDep,
) -> VendorList:
    return VendorList(items=[views.vendor_view(vault, one) for one in vendors.list_vendors(uow)])


@router.post(
    "/vendors",
    operation_id="createVendor",
    summary="Add somebody whom the society pays",
    status_code=201,
    responses=CONFLICT,
)
def create_vendor(
    uow: ManagesVendors,
    clock: ClockDep,
    vault: VaultDep,
    command: Once,
    body: VendorInput,
) -> VendorView:
    return command.run(
        uow, MANAGE_VENDORS, body, VendorView, lambda: _add_vendor(uow, clock, vault, body)
    )


@router.get(
    "/vendors/{vendor_id}",
    operation_id="getVendor",
    summary="One vendor",
)
def get_vendor(
    uow: Reads,
    vault: VaultDep,
    vendor_id: uuid.UUID,
) -> VendorView:
    return views.vendor_view(vault, vendors.read_vendor(uow, vendor_id))


@router.put(
    "/vendors/{vendor_id}",
    operation_id="updateVendor",
    summary="Change a vendor",
    responses=CONFLICT,
)
def update_vendor(
    uow: ManagesVendors,
    clock: ClockDep,
    vault: VaultDep,
    vendor_id: uuid.UUID,
    body: VendorUpdate,
) -> VendorView:
    return views.vendor_view(
        vault,
        vendors.change_vendor(
            uow,
            clock,
            vault,
            vendor_id,
            body.version,
            _vendor(body, active=body.active),
            keep_pan=body.keep_pan,
        ),
    )


@router.get(
    "/vendors/{vendor_id}/bank-details",
    operation_id="getVendorBank",
    summary="Where the vendor's money goes",
)
def get_vendor_bank(
    uow: Reads,
    vault: VaultDep,
    vendor_id: uuid.UUID,
) -> BankState:
    return _bank(uow, vault, vendor_id)


@router.post(
    "/vendors/{vendor_id}/bank-details",
    operation_id="proposeVendorBank",
    summary="Propose a bank account. It is used once another person has confirmed it",
    status_code=201,
    responses=CONFLICT,
)
def propose_vendor_bank(
    uow: ManagesVendors,
    clock: ClockDep,
    vault: VaultDep,
    vendor_id: uuid.UUID,
    body: BankInput,
) -> BankState:
    return _propose_bank(uow, clock, vault, vendor_id, body)


@router.post(
    "/vendor-bank-details/{bank_id}/approve",
    operation_id="approveVendorBank",
    summary="Confirm it, after asking the vendor in another way",
    responses=CONFLICT,
)
def approve_vendor_bank(
    uow: ApprovesBank,
    clock: ClockDep,
    vault: VaultDep,
    bank_id: uuid.UUID,
    body: BankDecision,
) -> BankState:
    return _decide_bank(uow, clock, vault, bank_id, body.how, approve=True)


@router.post(
    "/vendor-bank-details/{bank_id}/refuse",
    operation_id="refuseVendorBank",
    summary="Refuse it",
    responses=CONFLICT,
)
def refuse_vendor_bank(
    uow: ApprovesBank,
    clock: ClockDep,
    vault: VaultDep,
    bank_id: uuid.UUID,
    body: ReasonInput,
) -> BankState:
    return _decide_bank(uow, clock, vault, bank_id, body.reason, approve=False)


# Bills and credit notes


@router.get(
    "/vendor-bills",
    operation_id="listVendorBills",
    summary="Bills and credit notes of vendors, the latest first",
)
def list_vendor_bills(
    uow: Reads,
    show: Annotated[bills.Show, Query()] = "all",
    vendor_id: Annotated[uuid.UUID | None, Query()] = None,
    search: Search = None,
    cursor: Cursor = None,
    limit: Limit = 50,
) -> BillList:
    page = bills.list_bills(
        uow, show=show, vendor_id=vendor_id, search=search, cursor=cursor, limit=limit
    )
    return BillList(items=views.bill_summaries(uow, page.items), next_cursor=page.next_cursor)


@router.post(
    "/vendor-bills/preview",
    operation_id="previewVendorBill",
    summary="What a bill would come to, without saving it",
)
def preview_vendor_bill(
    uow: Reads,
    clock: ClockDep,
    body: BillPreviewInput,
) -> BillPreview:
    return views.preview(bills.preview_bill(uow, clock, _bill(body), body.bill_id))


@router.post(
    "/vendor-bills",
    operation_id="createVendorBill",
    summary="Enter a bill. It stays a draft until it is handed in",
    status_code=201,
    responses=CONFLICT,
)
def create_vendor_bill(
    uow: Prepares,
    clock: ClockDep,
    command: Once,
    body: BillInput,
) -> BillView:
    return command.run(
        uow,
        PREPARE,
        body,
        BillView,
        lambda: _shown(uow, clock, bills.save_bill(uow, clock, _bill(body))),
    )


@router.get(
    "/vendor-bills/{bill_id}",
    operation_id="getVendorBill",
    summary="One bill",
)
def get_vendor_bill(
    uow: Reads,
    clock: ClockDep,
    bill_id: uuid.UUID,
) -> BillView:
    return views.bill_view(uow, bills.read_bill(uow, clock, bill_id))


@router.put(
    "/vendor-bills/{bill_id}",
    operation_id="updateVendorBill",
    summary="Change a draft",
    responses=CONFLICT,
)
def update_vendor_bill(
    uow: Prepares,
    clock: ClockDep,
    bill_id: uuid.UUID,
    body: BillUpdate,
) -> BillView:
    return _shown(uow, clock, bills.save_bill(uow, clock, _bill(body), bill_id, body.version))


@router.post(
    "/vendor-bills/{bill_id}/submit",
    operation_id="submitVendorBill",
    summary="Hand it in for approval",
    responses=CONFLICT,
)
def submit_vendor_bill(
    uow: Prepares,
    clock: ClockDep,
    bill_id: uuid.UUID,
) -> BillView:
    return _shown(uow, clock, bills.submit_bill(uow, clock, bill_id))


@router.post(
    "/vendor-bills/{bill_id}/withdraw",
    operation_id="withdrawVendorBill",
    summary="Take it back for changes, or drop a draft",
    responses=CONFLICT,
)
def withdraw_vendor_bill(
    uow: Prepares,
    clock: ClockDep,
    bill_id: uuid.UUID,
) -> BillView:
    return _shown(uow, clock, bills.withdraw_bill(uow, clock, bill_id))


@router.post(
    "/vendor-bills/{bill_id}/approve",
    operation_id="approveVendorBill",
    summary="Approve it. Unless another office has to agree, it is posted",
    responses=CONFLICT,
)
def approve_vendor_bill(
    uow: Approves,
    clock: ClockDep,
    bill_id: uuid.UUID,
) -> BillView:
    return _shown(uow, clock, bills.approve_bill(uow, clock, bill_id))


@router.post(
    "/vendor-bills/{bill_id}/second",
    operation_id="secondVendorBill",
    summary="Agree as the second office. It is posted",
    responses=CONFLICT,
)
def second_vendor_bill(
    uow: Seconds,
    clock: ClockDep,
    bill_id: uuid.UUID,
) -> BillView:
    return _shown(uow, clock, bills.second_bill(uow, clock, bill_id))


@router.post(
    "/vendor-bills/{bill_id}/reject",
    operation_id="rejectVendorBill",
    summary="Send it back with a reason",
    responses=CONFLICT,
)
def reject_vendor_bill(
    uow: Reads,
    clock: ClockDep,
    bill_id: uuid.UUID,
    body: ReasonInput,
) -> BillView:
    return _shown(uow, clock, bills.reject_bill(uow, clock, bill_id, body.reason))


@router.post(
    "/vendor-bills/{bill_id}/request-cancel",
    operation_id="requestVendorBillCancel",
    summary="Ask to take back a posted bill",
    responses=CONFLICT,
)
def request_vendor_bill_cancel(
    uow: Prepares,
    clock: ClockDep,
    bill_id: uuid.UUID,
    body: CancelInput,
) -> BillView:
    return _shown(uow, clock, bills.ask_to_cancel_bill(uow, clock, bill_id, body.on, body.reason))


@router.post(
    "/vendor-bills/{bill_id}/cancel",
    operation_id="cancelVendorBill",
    summary="Agree to take it back. Nothing may be paid on it",
    responses=CONFLICT,
)
def cancel_vendor_bill(
    uow: Approves,
    clock: ClockDep,
    bill_id: uuid.UUID,
) -> BillView:
    return _shown(uow, clock, bills.cancel_bill(uow, clock, bill_id))


@router.post(
    "/vendor-bills/{bill_id}/refuse-cancel",
    operation_id="refuseVendorBillCancel",
    summary="Refuse to take it back",
    responses=CONFLICT,
)
def refuse_vendor_bill_cancel(
    uow: Approves,
    clock: ClockDep,
    bill_id: uuid.UUID,
    body: ReasonInput,
) -> BillView:
    return _shown(uow, clock, bills.refuse_bill_cancellation(uow, clock, bill_id, body.reason))


@router.post(
    "/vendor-bills/{bill_id}/link",
    operation_id="createVendorBillLink",
    summary="An address that opens the picture or PDF of the bill for some minutes",
)
def create_vendor_bill_link(
    uow: Reads, clock: ClockDep, files: FilesDep, bill_id: uuid.UUID
) -> BillLink:
    link = link_to(files, clock, bills.file_of(uow, bill_id))
    return BillLink(url=link.url, expires_at=link.expires_at)


# Payments


@router.get(
    "/payables",
    operation_id="listPayables",
    summary="What is owed to vendors, the oldest due first",
)
def list_payables(
    uow: ReadsPayments, vendor_id: Annotated[uuid.UUID | None, Query()] = None
) -> PayableList:
    found, funds = payments.list_payables(uow, vendor_id), Books(uow).funds
    names = views.vendor_names(uow, {one.left.item.vendor_id for one in found})
    return PayableList(
        items=[
            PayableView(
                id=one.left.item.id,
                vendor_id=one.left.item.vendor_id,
                vendor=names[one.left.item.vendor_id],
                side=one.left.item.side,
                source=one.left.item.document_kind,
                document_id=one.left.item.document_id,
                reference=one.left.item.reference,
                fund_id=one.left.item.fund_id,
                fund=funds[one.left.item.fund_id].name,
                due_on=one.left.item.due_on,
                amount=one.left.item.amount,
                unpaid=one.left.unpaid,
                free=one.free,
            )
            for one in found
        ]
    )


@router.get(
    "/vendor-payments",
    operation_id="listVendorPayments",
    summary="Payments to vendors and of tax, the latest first",
)
def list_vendor_payments(
    uow: ReadsPayments,
    show: Annotated[payments.Show, Query()] = "all",
    vendor_id: Annotated[uuid.UUID | None, Query()] = None,
    cursor: Cursor = None,
    limit: Limit = 50,
) -> VendorPaymentList:
    page = payments.list_payments(uow, show=show, vendor_id=vendor_id, cursor=cursor, limit=limit)
    return VendorPaymentList(
        items=views.payment_summaries(uow, page.items), next_cursor=page.next_cursor
    )


@router.post(
    "/vendor-payments",
    operation_id="prepareVendorPayment",
    summary="Ask to pay bills, an advance or tax",
    status_code=201,
    responses=CONFLICT,
)
def prepare_vendor_payment(
    uow: PreparesPayments,
    clock: ClockDep,
    command: Once,
    body: VendorPaymentInput,
) -> VendorPaymentView:
    return command.run(
        uow,
        PREPARE_PAYMENT,
        body,
        VendorPaymentView,
        lambda: _paid(uow, payments.prepare_payment(uow, clock, _payment(body))),
    )


@router.get(
    "/vendor-payments/{payment_id}",
    operation_id="getVendorPayment",
    summary="One payment",
)
def get_vendor_payment(
    uow: ReadsPayments,
    payment_id: uuid.UUID,
) -> VendorPaymentView:
    return views.payment_view(uow, payment_id)


@router.post(
    "/vendor-payments/{payment_id}/withdraw",
    operation_id="withdrawVendorPayment",
    summary="It is not needed after all",
    responses=CONFLICT,
)
def withdraw_vendor_payment(
    uow: PreparesPayments,
    clock: ClockDep,
    payment_id: uuid.UUID,
) -> VendorPaymentView:
    return _paid(uow, payments.withdraw_payment(uow, clock, payment_id))


@router.post(
    "/vendor-payments/{payment_id}/approve",
    operation_id="approveVendorPayment",
    summary="Allow it. Money moves outside this program",
    responses=CONFLICT,
)
def approve_vendor_payment(
    uow: ApprovesPayments,
    clock: ClockDep,
    payment_id: uuid.UUID,
) -> VendorPaymentView:
    return _paid(uow, payments.approve_payment(uow, clock, payment_id))


@router.post(
    "/vendor-payments/{payment_id}/second",
    operation_id="secondVendorPayment",
    summary="Agree as the second office",
    responses=CONFLICT,
)
def second_vendor_payment(
    uow: SecondsPayments,
    clock: ClockDep,
    payment_id: uuid.UUID,
) -> VendorPaymentView:
    return _paid(uow, payments.second_payment(uow, clock, payment_id))


@router.post(
    "/vendor-payments/{payment_id}/reject",
    operation_id="rejectVendorPayment",
    summary="Refuse it with a reason",
    responses=CONFLICT,
)
def reject_vendor_payment(
    uow: ReadsPayments,
    clock: ClockDep,
    payment_id: uuid.UUID,
    body: ReasonInput,
) -> VendorPaymentView:
    return _paid(uow, payments.reject_payment(uow, clock, payment_id, body.reason))


@router.post(
    "/vendor-payments/{payment_id}/record-paid",
    operation_id="recordVendorPaid",
    summary="Write down that an approved payment was made",
    responses=CONFLICT,
)
def record_vendor_paid(
    uow: PreparesPayments,
    clock: ClockDep,
    payment_id: uuid.UUID,
    body: PaidInput,
) -> VendorPaymentView:
    return _paid(uow, payments.record_paid(uow, clock, payment_id, body.paid_on, body.reference))


@router.post(
    "/vendor-payments/{payment_id}/request-cancel",
    operation_id="requestVendorPaymentCancel",
    summary="Ask to take back a payment, for example one that the bank returned",
    responses=CONFLICT,
)
def request_vendor_payment_cancel(
    uow: PreparesPayments,
    clock: ClockDep,
    payment_id: uuid.UUID,
    body: CancelInput,
) -> VendorPaymentView:
    return _paid(uow, payments.ask_to_cancel_payment(uow, clock, payment_id, body.on, body.reason))


@router.post(
    "/vendor-payments/{payment_id}/cancel",
    operation_id="cancelVendorPayment",
    summary="Agree to take it back. What it settled is owed again",
    responses=CONFLICT,
)
def cancel_vendor_payment(
    uow: ApprovesPayments,
    clock: ClockDep,
    payment_id: uuid.UUID,
) -> VendorPaymentView:
    return _paid(uow, payments.cancel_payment(uow, clock, payment_id))


@router.post(
    "/vendor-payments/{payment_id}/refuse-cancel",
    operation_id="refuseVendorPaymentCancel",
    summary="Refuse to take it back",
    responses=CONFLICT,
)
def refuse_vendor_payment_cancel(
    uow: ApprovesPayments,
    clock: ClockDep,
    payment_id: uuid.UUID,
    body: ReasonInput,
) -> VendorPaymentView:
    return _paid(uow, payments.refuse_payment_cancellation(uow, clock, payment_id, body.reason))


# Budget


@router.get(
    "/budget",
    operation_id="getBudget",
    summary="The plan of a year beside what happened",
)
def get_budget(
    uow: ReadsPayments,
    year_id: Annotated[uuid.UUID, Query()],
) -> BudgetView:
    return views.budget_view(uow, budgets.read_budget(uow, year_id))


@router.put(
    "/budget",
    operation_id="saveBudget",
    summary="Save the draft. The approved budget holds until the draft is approved",
    responses=CONFLICT,
)
def save_budget(
    uow: PreparesBudget,
    clock: ClockDep,
    body: BudgetInput,
) -> BudgetDraft:
    return _save_budget(uow, clock, body)


@router.post(
    "/budgets/{budget_id}/submit",
    operation_id="submitBudget",
    summary="Hand it in for approval",
    responses=CONFLICT,
)
def submit_budget(
    uow: PreparesBudget,
    clock: ClockDep,
    budget_id: uuid.UUID,
) -> DoneView:
    return _done(budgets.submit_budget(uow, clock, budget_id))


@router.post(
    "/budgets/{budget_id}/withdraw",
    operation_id="withdrawBudget",
    summary="Take it back for changes, or drop a draft",
    responses=CONFLICT,
)
def withdraw_budget(
    uow: PreparesBudget,
    clock: ClockDep,
    budget_id: uuid.UUID,
) -> DoneView:
    return _done(budgets.withdraw_budget(uow, clock, budget_id))


@router.post(
    "/budgets/{budget_id}/approve",
    operation_id="approveBudget",
    summary="Approve it. It replaces the one before",
    responses=CONFLICT,
)
def approve_budget(
    uow: ApprovesBudget,
    clock: ClockDep,
    budget_id: uuid.UUID,
) -> DoneView:
    return _done(budgets.decide_budget(uow, clock, budget_id, approve=True, reason=None))


@router.post(
    "/budgets/{budget_id}/reject",
    operation_id="rejectBudget",
    summary="Send it back with a reason",
    responses=CONFLICT,
)
def reject_budget(
    uow: ApprovesBudget,
    clock: ClockDep,
    budget_id: uuid.UUID,
    body: ReasonInput,
) -> DoneView:
    return _done(budgets.decide_budget(uow, clock, budget_id, approve=False, reason=body.reason))


# Registers


@router.get(
    "/vendor-ageing",
    operation_id="getVendorAgeing",
    summary="How long what is owed to vendors is overdue",
)
def get_vendor_ageing(
    uow: ReadsPayments,
    as_of: Annotated[Day, Query()],
) -> VendorAgeing:
    return VendorAgeing.model_validate(registers.vendor_ageing(uow, as_of))


@router.get(
    "/tds-register",
    operation_id="getTdsRegister",
    summary="Tax kept back from vendors between two days",
)
def get_tds_register(
    uow: ReadsPayments,
    vault: VaultDep,
    start: Annotated[Day, Query()],
    end: Annotated[Day, Query()],
) -> TdsRegister:
    return _tds(uow, vault, registers.tds_register(uow, start, end))


@router.get(
    "/tds-to-pay",
    operation_id="listTdsToPay",
    summary="Tax kept back that nobody has asked to pay to the government yet",
)
def list_tds_to_pay(
    uow: ReadsPayments,
    vault: VaultDep,
) -> TdsRegister:
    return _tds(uow, vault, registers.tds_register(uow, unpaid=True))


@router.get(
    "/gst-purchases",
    operation_id="getGstPurchases",
    summary="Tax on the bills of vendors between two days",
)
def get_gst_purchases(
    uow: ReadsPayments,
    start: Annotated[Day, Query()],
    end: Annotated[Day, Query()],
) -> GstPurchases:
    return _gst(registers.gst_purchases(uow, start, end))
