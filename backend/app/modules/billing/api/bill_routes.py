"""Charges, bills, corrections and statements."""

import uuid
from collections.abc import Sequence
from datetime import timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import Depends, Query, Response

from app.core.database import SocietyUnitOfWork
from app.core.events import EnterSociety
from app.core.fields import Cursor, Day, Limit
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
from app.modules.accounting.public import ZERO
from app.modules.billing.api.bill_schemas import (
    AdjustmentInput,
    AdjustmentList,
    AdjustmentView,
    AgeingRowView,
    AgeingView,
    ChargeHeadInput,
    ChargeHeadList,
    ChargeHeadUpdate,
    ChargeHeadView,
    ChargePriceInput,
    ChargePriceView,
    GstChargedView,
    GstDocumentView,
    GstFigures,
    GstMonthView,
    InterestView,
    InvoiceDetailView,
    InvoiceLineView,
    InvoiceList,
    InvoiceView,
    MyAccountView,
    MyDues,
    MyDueView,
    NoteLineView,
    NoteView,
    PolicyInput,
    PolicyList,
    PolicyView,
    PreviewInput,
    PreviewLineView,
    PreviewView,
    ReadingList,
    ReadingsInput,
    ReadingView,
    RunChoices,
    RunDetail,
    RunInput,
    RunItemView,
    RunLineView,
    RunList,
    RunProblem,
    RunUpdate,
    RunView,
    StatementRowView,
    StatementView,
)
from app.modules.billing.api.routes import account_values
from app.modules.billing.api.schemas import ReasonInput, ReceivableAccountView
from app.modules.billing.application import (
    adjustments,
    gst,
    own,
    papers,
    runs,
    settings,
    statements,
)
from app.modules.billing.application.accounts import show_accounts
from app.modules.billing.application.common import (
    APPROVE_ADJUSTMENT,
    APPROVE_RUN,
    MANAGE_CHARGES,
    PREPARE_ADJUSTMENT,
    PREPARE_RUN,
    READ_ACCOUNTS,
    READ_OWN,
    SECOND_ADJUSTMENT,
)
from app.modules.billing.domain.charges import AppliesTo, Per, read_rule
from app.modules.billing.infrastructure.tables import Adjustment, ChargePolicy
from app.shared.wording import Language

router = society_router("billing")
CONFLICT = problem_responses(409)

Reads = Annotated[SocietyUnitOfWork, in_society(READ_ACCOUNTS)]
ManagesCharges = Annotated[SocietyUnitOfWork, in_society(MANAGE_CHARGES)]
PreparesRun = Annotated[SocietyUnitOfWork, in_society(PREPARE_RUN)]
ApprovesRun = Annotated[SocietyUnitOfWork, in_society(APPROVE_RUN)]
PreparesAdjustment = Annotated[SocietyUnitOfWork, in_society(PREPARE_ADJUSTMENT)]
ApprovesAdjustment = Annotated[SocietyUnitOfWork, in_society(APPROVE_ADJUSTMENT)]
SecondsAdjustment = Annotated[SocietyUnitOfWork, in_society(SECOND_ADJUSTMENT)]
ReadsOwn = Annotated[SocietyUnitOfWork, in_society(READ_OWN)]
Once = Annotated[IdempotentCommand, Depends()]


# Policy


@router.get(
    "/billing-policies",
    operation_id="listBillingPolicies",
    summary="How the society bills, now and before",
)
def get_policies(uow: Reads) -> PolicyList:
    return PolicyList(
        items=[PolicyView.model_validate(one) for one in settings.list_policies(uow)],
        interest_cap_percent=settings.interest_cap(uow),
    )


@router.post(
    "/billing-policies",
    operation_id="addBillingPolicy",
    summary="Change how the society bills, from a day after the last bill",
    status_code=201,
)
def post_policy(uow: ManagesCharges, clock: ClockDep, body: PolicyInput) -> PolicyView:
    new = settings.PolicyDetails(**body.model_dump())
    return PolicyView.model_validate(settings.save_policy(uow, clock, new))


# Charges


@router.get(
    "/charge-heads",
    operation_id="listChargeHeads",
    summary="What members are charged for, with every price",
)
def get_heads(uow: Reads) -> ChargeHeadList:
    return ChargeHeadList(items=[_head(one) for one in settings.list_heads(uow)])


def _head(one: settings.HeadShown) -> ChargeHeadView:
    head = one.head
    names = ChargeHeadView.model_fields.keys() - {"prices"}
    return ChargeHeadView(
        **{name: getattr(head, name) for name in names},
        prices=[_price(row) for row in one.policies],
    )


def _price(row: ChargePolicy) -> ChargePriceView:
    return ChargePriceView(
        id=row.id,
        starts_on=row.starts_on,
        ends_on=row.ends_on,
        per=Per(row.per),
        rule=read_rule(row.rule),
        applies_to=AppliesTo.model_validate(row.applies_to),
        decision=row.decision,
        accepted=row.accepted,
        created_at=row.created_at,
    )


def _head_by_id(uow: SocietyUnitOfWork, head_id: uuid.UUID) -> ChargeHeadView:
    return next(_head(one) for one in settings.list_heads(uow) if one.head.id == head_id)


@router.post("/charge-heads", operation_id="addChargeHead", summary="Add a charge", status_code=201)
def post_head(uow: ManagesCharges, clock: ClockDep, body: ChargeHeadInput) -> ChargeHeadView:
    row = settings.save_head(uow, clock, settings.HeadDetails(**body.model_dump()))
    return _head_by_id(uow, row.id)


@router.put(
    "/charge-heads/{head_id}",
    operation_id="updateChargeHead",
    summary="Change a charge. Bills that exist stay as they are",
    responses=CONFLICT,
)
def put_head(
    uow: ManagesCharges, clock: ClockDep, head_id: uuid.UUID, body: ChargeHeadUpdate
) -> ChargeHeadView:
    new = settings.HeadDetails(**body.model_dump(exclude={"version"}))
    settings.save_head(uow, clock, new, head_id, body.version)
    return _head_by_id(uow, head_id)


def _price_details(body: ChargePriceInput) -> settings.ChargePolicyDetails:
    return settings.ChargePolicyDetails(
        body.starts_on, body.ends_on, body.per, body.rule, body.applies_to, body.decision
    )


@router.post(
    "/charge-heads/{head_id}/prices",
    operation_id="addChargePrice",
    summary="What it costs from a day on. A price that a state rule may not allow has to be"
    " accepted",
    status_code=201,
    responses=CONFLICT,
)
def post_price(
    uow: ManagesCharges, clock: ClockDep, head_id: uuid.UUID, body: ChargePriceInput
) -> ChargeHeadView:
    settings.add_charge_policy(uow, clock, head_id, _price_details(body), body.accepted)
    return _head_by_id(uow, head_id)


@router.post(
    "/charge-heads/{head_id}/preview",
    operation_id="previewCharge",
    summary="What each flat would pay with this price",
)
def post_preview(uow: Reads, head_id: uuid.UUID, body: PreviewInput) -> PreviewView:
    found = settings.preview(uow, head_id, _price_details(body), body.months)
    return PreviewView(
        lines=[
            PreviewLineView(
                unit_id=one.unit.id,
                flat=one.unit.label,
                amount=one.charge.amount,
                problem=one.charge.problem,
                inputs=dict(one.charge.inputs),
            )
            for one in found.lines
        ],
        total=found.total,
        departures=list(found.departures),
    )


@router.get(
    "/charge-heads/{head_id}/readings",
    operation_id="listReadings",
    summary="What was typed for each flat, for the bill that begins on this day",
)
def get_readings(uow: Reads, head_id: uuid.UUID, starts_on: Day) -> ReadingList:
    return _readings(uow, head_id, starts_on)


def _readings(uow: SocietyUnitOfWork, head_id: uuid.UUID, starts_on: Day) -> ReadingList:
    found = settings.list_readings(uow, head_id, starts_on)
    return ReadingList(items=[ReadingView.model_validate(one) for one in found])


@router.put(
    "/charge-heads/{head_id}/readings",
    operation_id="saveReadings",
    summary="Type or correct the quantities of some flats",
)
def put_readings(
    uow: ManagesCharges, clock: ClockDep, head_id: uuid.UUID, body: ReadingsInput
) -> ReadingList:
    quantities = {one.unit_id: one.quantity for one in body.readings}
    settings.save_readings(uow, clock, head_id, body.starts_on, quantities)
    return _readings(uow, head_id, body.starts_on)


# Bill runs


def _run_values(uow: SocietyUnitOfWork, shown: Sequence[runs.RunShown]) -> list[dict[str, Any]]:
    people = {row.run.submitted_by or row.run.updated_by for row in shown}
    names = names_of(uow, people | {row.run.decided_by for row in shown})
    me = uow.context.actor.user_id
    found = []
    for one in shown:
        run, totals = one.run, one.totals
        prepared_by = run.submitted_by or run.updated_by
        found.append(
            {
                "id": run.id,
                "version": run.version,
                "kind": run.kind,
                "status": run.status,
                "starts_on": run.starts_on,
                "months": run.months,
                "bill_date": run.bill_date,
                "due_on": run.due_on,
                "head_ids": run.head_ids,
                "left_out": run.left_out,
                "reason": run.reason,
                "problem": run.problem,
                "bills": totals.bills,
                "problems": totals.problems,
                "charges": totals.charges,
                "interest": totals.interest,
                "tax": totals.tax,
                "total": totals.total,
                "issued": totals.issued,
                "issued_total": totals.issued_total,
                "prepared_by": names.get(prepared_by) if prepared_by else None,
                "prepared_by_me": me in (run.submitted_by, run.created_by, run.updated_by),
                "decided_by": names.get(run.decided_by) if run.decided_by else None,
                "decision_reason": run.decision_reason,
            }
        )
    return found


@router.get("/bill-runs", operation_id="listBillRuns", summary="Bills for all flats, latest first")
def get_runs(uow: Reads) -> RunList:
    return RunList(items=[RunView(**one) for one in _run_values(uow, runs.list_runs(uow))])


@router.get(
    "/bill-runs/{run_id}",
    operation_id="getBillRun",
    summary="Each flat with its bill, and what is in the way",
)
def get_run(uow: Reads, run_id: uuid.UUID) -> RunDetail:
    return _run(uow, run_id)


def _run(uow: SocietyUnitOfWork, run_id: uuid.UUID) -> RunDetail:
    shown = runs.read_run(uow, run_id)
    return RunDetail(
        **_run_values(uow, [shown])[0],
        items=[
            RunItemView(
                unit_id=one.item.unit_id,
                flat=one.flat,
                party_name=one.party,
                lines=[
                    RunLineView(name=line["name"], amount=line["amount"], inputs=line["inputs"])
                    for line in one.item.lines
                ],
                charges=one.item.charges,
                interest=one.item.interest,
                tax=one.item.tax,
                total=one.item.total,
                previous=one.item.previous,
                problems=[
                    RunProblem(code=problem["code"] or "", charge=problem["charge"])
                    for problem in one.item.problems
                ],
                left_out=one.left_out,
                invoice_id=one.invoice_id,
            )
            for one in shown.items
        ],
    )


@router.post(
    "/bill-runs",
    operation_id="prepareBillRun",
    summary="Work out the bills of some months for all flats",
    status_code=201,
    responses=CONFLICT,
)
def post_run(uow: PreparesRun, clock: ClockDep, body: RunInput) -> RunDetail:
    return _run(uow, runs.prepare_run(uow, clock, runs.RunDetails(**body.model_dump())).id)


def _changed(body: RunChoices, shown: runs.RunShown) -> runs.RunDetails:
    return runs.RunDetails(
        kind=shown.run.kind,
        starts_on=shown.run.starts_on,
        months=shown.run.months,
        **body.model_dump(exclude={"version"}),
    )


@router.put(
    "/bill-runs/{run_id}",
    operation_id="changeBillRun",
    summary="Change a draft, and work everything out again",
    responses=CONFLICT,
)
def put_run(uow: PreparesRun, clock: ClockDep, run_id: uuid.UUID, body: RunUpdate) -> RunDetail:
    new = _changed(body, runs.read_run(uow, run_id))
    runs.change_run(uow, clock, run_id, new, body.version)
    return _run(uow, run_id)


@router.post(
    "/bill-runs/{run_id}/submit",
    operation_id="submitBillRun",
    summary="Hand the bills in for approval",
    responses=CONFLICT,
)
def post_run_submit(uow: PreparesRun, clock: ClockDep, run_id: uuid.UUID) -> RunDetail:
    runs.submit_run(uow, clock, run_id)
    return _run(uow, run_id)


@router.post(
    "/bill-runs/{run_id}/withdraw",
    operation_id="withdrawBillRun",
    summary="Take it back for changes, or drop a draft",
    responses=CONFLICT,
)
def post_run_withdraw(uow: PreparesRun, clock: ClockDep, run_id: uuid.UUID) -> RunDetail:
    runs.withdraw_run(uow, clock, run_id)
    return _run(uow, run_id)


@router.post(
    "/bill-runs/{run_id}/reject",
    operation_id="rejectBillRun",
    summary="Send it back with a reason",
    responses=CONFLICT,
)
def post_run_reject(
    uow: ApprovesRun, clock: ClockDep, run_id: uuid.UUID, body: ReasonInput
) -> RunDetail:
    runs.reject_run(uow, clock, run_id, body.reason)
    return _run(uow, run_id)


@router.post(
    "/bill-runs/{run_id}/approve",
    operation_id="approveBillRun",
    summary="Issue the bills. This goes on in the background",
    responses=CONFLICT,
)
def post_run_approve(uow: ApprovesRun, clock: ClockDep, run_id: uuid.UUID) -> RunDetail:
    runs.approve_run(uow, clock, run_id)
    return _run(uow, run_id)


@router.post(
    "/bill-runs/{run_id}/continue",
    operation_id="continueBillRun",
    summary="Go on with bills that stopped. None is issued twice",
    responses=CONFLICT,
)
def post_run_continue(uow: ApprovesRun, clock: ClockDep, run_id: uuid.UUID) -> RunDetail:
    runs.continue_run(uow, clock, run_id)
    return _run(uow, run_id)


# Bills and notes


def _invoice_values(one: statements.InvoiceShown) -> dict[str, Any]:
    names = InvoiceView.model_fields.keys() - {"state", "unpaid"}
    return {
        **{name: getattr(one.invoice, name) for name in names},
        "state": one.state,
        "unpaid": one.unpaid,
    }


@router.get("/invoices", operation_id="listInvoices", summary="Bills, the latest first")
def get_invoices(
    uow: Reads,
    account_id: Annotated[uuid.UUID | None, Query()] = None,
    run_id: Annotated[uuid.UUID | None, Query()] = None,
    cursor: Cursor = None,
    limit: Limit = 50,
) -> InvoiceList:
    page = statements.list_invoices(
        uow, account_id=account_id, run_id=run_id, cursor=cursor, limit=limit
    )
    return InvoiceList(
        items=[InvoiceView(**_invoice_values(one)) for one in page.items],
        next_cursor=page.next_cursor,
    )


def _invoice(found: statements.InvoiceDetail) -> InvoiceDetailView:
    row = found.shown.invoice
    one_day = timedelta(days=1)
    return InvoiceDetailView(
        **_invoice_values(found.shown),
        account_id=row.account_id,
        replaces_id=row.replaces_id,
        brought_forward=row.brought_forward,
        payable=max(row.total + row.brought_forward, ZERO),
        payment_note=row.payment_note,
        lines=[InvoiceLineView.model_validate(line) for line in found.lines],
        interest=[
            InterestView(
                reference=one.reference,
                since=one.row.days.lower,
                until=one.row.days.upper - one_day,
                days=(one.row.days.upper - one.row.days.lower).days,
                principal=one.row.principal,
                percent=one.row.percent,
                amount=one.row.amount,
            )
            for one in found.interest
            if one.row.days.lower and one.row.days.upper
        ],
    )


@router.get("/invoices/{invoice_id}", operation_id="getInvoice", summary="One bill, in full")
def get_invoice(uow: Reads, invoice_id: uuid.UUID) -> InvoiceDetailView:
    return _invoice(statements.read_invoice(uow, invoice_id))


@router.get(
    "/invoices/{invoice_id}/pdf",
    operation_id="getInvoicePdf",
    summary="A bill as PDF",
    response_class=Response,
    responses=PDF_RESPONSE,
)
def get_invoice_pdf(
    steps: Annotated[EnterSociety, in_society_steps(READ_ACCOUNTS)], invoice_id: uuid.UUID
) -> Response:
    with steps() as uow:
        paper = papers.read_bill_paper(uow, invoice_id)
    return pdf_response(paper)


def _note(found: statements.NoteDetail) -> NoteView:
    names = NoteView.model_fields.keys() - {"lines"}
    return NoteView(
        **{name: getattr(found.note, name) for name in names},
        lines=[NoteLineView.model_validate(line) for line in found.lines],
    )


@router.get(
    "/billing-notes/{note_id}", operation_id="getBillingNote", summary="A credit or debit note"
)
def get_note(uow: Reads, note_id: uuid.UUID) -> NoteView:
    return _note(statements.read_note(uow, note_id))


# Statement and ageing


def _statement(found: statements.Statement) -> StatementView:
    return StatementView(
        account=ReceivableAccountView(**account_values(found.account)),
        start=found.start,
        end=found.end,
        opening=found.opening,
        rows=[StatementRowView.model_validate(row) for row in found.rows],
        closing=found.closing,
    )


@router.get(
    "/receivable-accounts/{account_id}/statement",
    operation_id="getAccountStatement",
    summary="Everything on one account between two days, with the balance after each",
)
def get_statement(uow: Reads, account_id: uuid.UUID, start: Day, end: Day) -> StatementView:
    return _statement(statements.read_statement(uow, account_id, start, end))


@router.get("/dues-ageing", operation_id="getDuesAgeing", summary="How long dues have been unpaid")
def get_ageing(uow: Reads, as_of: Day) -> AgeingView:
    found = statements.read_ageing(uow, as_of)
    return AgeingView(
        as_of=found.as_of,
        rows=[
            AgeingRowView(
                account_id=row.account.account.id,
                flat=row.account.flat,
                party_name=row.account.party,
                former=row.account.account.closed_to_bills_on is not None,
                amounts=list(row.amounts),
                total=row.total,
            )
            for row in found.rows
        ],
        totals=list(found.totals),
        total=sum(found.totals),
    )


def _figures(sums: gst.GstSums) -> dict[str, Decimal]:
    return {name: getattr(sums, name) for name in GstFigures.model_fields}


@router.get(
    "/gst-charged",
    operation_id="getGstCharged",
    summary="GST on the bills and notes of these days, for the returns of the society",
)
def get_gst_charged(uow: Reads, start: Day, end: Day) -> GstChargedView:
    found = gst.gst_charged(uow, start, end)
    return GstChargedView(
        start=start,
        end=end,
        months=[GstMonthView(month=one.month, **_figures(one.sums)) for one in found.months],
        documents=[
            GstDocumentView.model_validate(
                {
                    "kind": one.kind,
                    "document_id": one.id,
                    "number": one.number,
                    "on": one.on,
                    "flat": one.flat,
                    "party_name": one.member,
                    "service_code": one.service_code,
                    "rate": one.rate,
                    **_figures(one.sums),
                }
            )
            for one in found.documents
        ],
        total=GstFigures(**_figures(found.total)),
    )


# Corrections


def _adjustments(uow: SocietyUnitOfWork, rows: Sequence[Adjustment]) -> list[AdjustmentView]:
    accounts = {one.account.id: one for one in show_accounts(uow, {row.account_id for row in rows})}
    names = names_of(
        uow, {who for row in rows for who in (row.created_by, row.decided_by, row.seconded_by)}
    )
    me = uow.context.actor.user_id

    def name(who: uuid.UUID | None) -> str | None:
        return names.get(who) if who else None

    return [
        AdjustmentView(
            id=row.id,
            kind=row.kind,
            cause=row.details["cause"],
            status=row.status,
            account_id=row.account_id,
            flat=accounts[row.account_id].flat,
            party_name=accounts[row.account_id].party,
            on=row.on_date,
            total=row.total,
            reason=row.reason,
            prepared_by=name(row.created_by),
            prepared_by_me=row.created_by == me,
            decided_by=name(row.decided_by),
            decided_by_me=row.decided_by == me,
            seconded_by=name(row.seconded_by),
            decision_reason=row.decision_reason,
            note_id=row.note_id,
        )
        for row in rows
    ]


@router.get(
    "/adjustments",
    operation_id="listAdjustments",
    summary="Corrections to what members owe, the latest first",
)
def get_adjustments(
    uow: Reads,
    show: Annotated[Literal["waiting", "all"], Query()] = "all",
    cursor: Cursor = None,
    limit: Limit = 50,
) -> AdjustmentList:
    page = adjustments.list_adjustments(uow, waiting=show == "waiting", cursor=cursor, limit=limit)
    return AdjustmentList(items=_adjustments(uow, page.items), next_cursor=page.next_cursor)


@router.post(
    "/adjustments",
    operation_id="prepareAdjustment",
    summary="Ask for a credit note, a debit note, a write-off or a transfer of dues",
    status_code=201,
    responses=CONFLICT,
)
def post_adjustment(
    uow: PreparesAdjustment, clock: ClockDep, command: Once, body: AdjustmentInput
) -> AdjustmentView:
    def prepare() -> AdjustmentView:
        values = body.model_dump(exclude={"amounts"})
        amounts = {one.component_id: one.amount for one in body.amounts}
        new = adjustments.AdjustmentDetails(**values, amounts=amounts)
        return _adjustments(uow, [adjustments.prepare_adjustment(uow, clock, new)])[0]

    return command.run(uow, PREPARE_ADJUSTMENT, body, AdjustmentView, prepare)


@router.post(
    "/adjustments/{adjustment_id}/withdraw",
    operation_id="withdrawAdjustment",
    summary="Take the request back",
    responses=CONFLICT,
)
def post_adjustment_withdraw(
    uow: PreparesAdjustment, clock: ClockDep, adjustment_id: uuid.UUID
) -> AdjustmentView:
    return _adjustments(uow, [adjustments.withdraw_adjustment(uow, clock, adjustment_id)])[0]


@router.post(
    "/adjustments/{adjustment_id}/approve",
    operation_id="approveAdjustment",
    summary="Agree. A write-off and a transfer then wait for another office",
    responses=CONFLICT,
)
def post_adjustment_approve(
    uow: ApprovesAdjustment, clock: ClockDep, adjustment_id: uuid.UUID
) -> AdjustmentView:
    return _adjustments(uow, [adjustments.approve_adjustment(uow, clock, adjustment_id)])[0]


@router.post(
    "/adjustments/{adjustment_id}/reject",
    operation_id="rejectAdjustment",
    summary="Refuse it with a reason",
    responses=CONFLICT,
)
def post_adjustment_reject(
    uow: ApprovesAdjustment, clock: ClockDep, adjustment_id: uuid.UUID, body: ReasonInput
) -> AdjustmentView:
    row = adjustments.reject_adjustment(uow, clock, adjustment_id, body.reason)
    return _adjustments(uow, [row])[0]


@router.post(
    "/adjustments/{adjustment_id}/second",
    operation_id="secondAdjustment",
    summary="Agree to a write-off or a transfer after the treasurer",
    responses=CONFLICT,
)
def post_adjustment_second(
    uow: SecondsAdjustment, clock: ClockDep, adjustment_id: uuid.UUID
) -> AdjustmentView:
    return _adjustments(uow, [adjustments.second_adjustment(uow, clock, adjustment_id)])[0]


@router.post(
    "/adjustments/{adjustment_id}/decline",
    operation_id="declineAdjustment",
    summary="Refuse a write-off or a transfer after the treasurer",
    responses=CONFLICT,
)
def post_adjustment_decline(
    uow: SecondsAdjustment, clock: ClockDep, adjustment_id: uuid.UUID, body: ReasonInput
) -> AdjustmentView:
    row = adjustments.reject_adjustment(uow, clock, adjustment_id, body.reason, SECOND_ADJUSTMENT)
    return _adjustments(uow, [row])[0]


# Own


@router.get("/my-dues", operation_id="getMyDues", summary="What the person owes for each flat")
def get_my_dues(uow: ReadsOwn) -> MyDues:
    return MyDues(
        items=[
            MyAccountView(
                **account_values(one.detail.shown),
                dues=[
                    MyDueView(
                        reference=item.reference,
                        source=item.source_type,
                        source_id=item.source_id,
                        due_on=item.due_on,
                        total=item.total,
                        unpaid=sum(due.unpaid for due in dues),
                    )
                    for item, dues in one.detail.items
                ],
                invoices=[InvoiceView(**_invoice_values(row)) for row in one.invoices],
            )
            for one in own.my_dues(uow)
        ]
    )


@router.get(
    "/my-dues/{account_id}/statement",
    operation_id="getMyStatement",
    summary="Everything on one's own account between two days",
)
def get_my_statement(uow: ReadsOwn, account_id: uuid.UUID, start: Day, end: Day) -> StatementView:
    return _statement(own.my_statement(uow, account_id, start, end))


@router.get("/my-invoices/{invoice_id}", operation_id="getMyInvoice", summary="One of one's bills")
def get_my_invoice(uow: ReadsOwn, invoice_id: uuid.UUID) -> InvoiceDetailView:
    return _invoice(own.my_invoice(uow, invoice_id))


@router.get(
    "/my-invoices/{invoice_id}/pdf",
    operation_id="getMyInvoicePdf",
    summary="One of one's bills as PDF",
    response_class=Response,
    responses=PDF_RESPONSE,
)
def get_my_invoice_pdf(
    steps: Annotated[EnterSociety, in_society_steps(READ_OWN)],
    invoice_id: uuid.UUID,
    language: Language = Language.ENGLISH,
) -> Response:
    with steps() as uow:
        paper = own.my_bill_paper(uow, invoice_id, language)
    return pdf_response(paper)


@router.get(
    "/my-billing-notes/{note_id}",
    operation_id="getMyBillingNote",
    summary="A credit or debit note on one's own account",
)
def get_my_note(uow: ReadsOwn, note_id: uuid.UUID) -> NoteView:
    return _note(own.my_note(uow, note_id))
