"""What a society brings from its old books, and what each member owes."""

import uuid
from collections.abc import Sequence
from typing import Annotated, Any

from fastapi import Query

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.http import ClockDep, in_society, problem_responses, society_router
from app.modules.access.public import names_of
from app.modules.accounting.public import Books, Line, SubLedgerKind
from app.modules.billing.api.dependencies import BillingDep
from app.modules.billing.api.schemas import (
    AdvanceInput,
    AdvanceView,
    AgreementView,
    BroughtDueView,
    ComponentView,
    DueInput,
    OpeningInput,
    OpeningLineView,
    OpeningProblem,
    OpeningState,
    OpeningView,
    OpenItemView,
    ReasonInput,
    ReceivableAccountDetail,
    ReceivableAccountList,
    ReceivableAccountView,
)
from app.modules.billing.application.accounts import AccountShown, list_accounts, read_account
from app.modules.billing.application.brought import list_brought
from app.modules.billing.application.common import (
    APPROVE_OPENING,
    PREPARE_OPENING,
    READ_ACCOUNTS,
    READ_BOOKS,
)
from app.modules.billing.application.opening import (
    AdvancePaid,
    Due,
    OpeningDetails,
    find_opening,
    post_opening,
    reject_opening,
    save_opening,
    submit_opening,
    withdraw_opening,
)
from app.modules.billing.application.settings import list_heads
from app.modules.people.public import known_parties

router = society_router("billing")
CONFLICT = problem_responses(409)

Reads = Annotated[SocietyUnitOfWork, in_society(READ_ACCOUNTS)]
ReadsBooks = Annotated[SocietyUnitOfWork, in_society(READ_BOOKS)]
Prepares = Annotated[SocietyUnitOfWork, in_society(PREPARE_OPENING)]
Approves = Annotated[SocietyUnitOfWork, in_society(APPROVE_OPENING)]


@router.get(
    "/opening-balance",
    operation_id="getOpeningBalance",
    summary="What the society brings from its old books, and whether it adds up",
    responses=CONFLICT,
)
def get_opening(uow: ReadsBooks, clock: ClockDep) -> OpeningState:
    return _state(uow, clock)


def _state(uow: SocietyUnitOfWork, clock: Clock) -> OpeningState:
    found = find_opening(uow, clock)
    brought = [BroughtDueView.model_validate(one) for one in list_brought(uow)]
    if found is None:
        return OpeningState(opening=None, brought=brought)
    row, new, examined = found.row, found.details, found.examined
    prepared_by = row.submitted_by or row.updated_by
    names = names_of(uow, {prepared_by, row.decided_by})
    funds = Books(uow).funds
    return OpeningState(
        brought=brought,
        opening=OpeningView(
            version=row.version,
            status=row.status,
            on=examined.on,
            interest_known=new.interest_known,
            lines=_lines(uow, new.lines),
            dues=[DueInput.model_validate(one) for one in new.dues],
            advances=[AdvanceInput.model_validate(one) for one in new.advances],
            debit=examined.debit,
            credit=examined.credit,
            difference=abs(examined.debit - examined.credit),
            agreements=[
                AgreementView(
                    kind=one.kind,
                    fund_id=one.fund_id,
                    fund_name=funds[one.fund_id].name if one.fund_id in funds else "",
                    in_books=one.in_books,
                    by_flat=one.by_flat,
                    difference=one.difference,
                )
                for one in examined.agreements
            ],
            problems=[OpeningProblem(field=one.field, code=one.code) for one in examined.problems],
            prepared_by=names.get(prepared_by) if prepared_by else None,
            prepared_by_me=uow.context.actor.user_id
            in (row.submitted_by, row.created_by, row.updated_by),
            submitted_at=row.submitted_at,
            decided_by=names.get(row.decided_by) if row.decided_by else None,
            decision_reason=row.decision_reason,
            entry_id=row.entry_id,
        ),
    )


def _lines(uow: SocietyUnitOfWork, lines: Sequence[Line]) -> list[OpeningLineView]:
    of = [line.sub_ledger for line in lines]
    parties = known_parties(uow, {one.id for one in of if one and one.kind is SubLedgerKind.PARTY})
    return [
        OpeningLineView(
            account_id=line.account_id,
            fund_id=line.fund_id,
            debit=line.debit,
            credit=line.credit,
            sub_ledger_kind=line.sub_ledger.kind if line.sub_ledger else None,
            sub_ledger_id=line.sub_ledger.id if line.sub_ledger else None,
            party_name=parties[line.sub_ledger.id].display_name
            if line.sub_ledger and line.sub_ledger.id in parties
            else None,
        )
        for line in lines
    ]


@router.put(
    "/opening-balance",
    operation_id="saveOpeningBalance",
    summary="Save the draft. It may still be wrong",
    responses=CONFLICT,
)
def put_opening(uow: Prepares, clock: ClockDep, body: OpeningInput) -> OpeningState:
    new = OpeningDetails(
        [line.as_line() for line in body.lines],
        [Due(**one.model_dump()) for one in body.dues],
        [AdvancePaid(**one.model_dump()) for one in body.advances],
        body.interest_known,
    )
    save_opening(uow, clock, new, body.version)
    return _state(uow, clock)


@router.post(
    "/opening-balance/submit",
    operation_id="submitOpeningBalance",
    summary="Hand it in for approval",
    responses=CONFLICT,
)
def post_submit(uow: Prepares, clock: ClockDep) -> OpeningState:
    submit_opening(uow, clock)
    return _state(uow, clock)


@router.post(
    "/opening-balance/withdraw",
    operation_id="withdrawOpeningBalance",
    summary="Take it back for changes",
    responses=CONFLICT,
)
def post_withdraw(uow: Prepares, clock: ClockDep) -> OpeningState:
    withdraw_opening(uow, clock)
    return _state(uow, clock)


@router.post(
    "/opening-balance/reject",
    operation_id="rejectOpeningBalance",
    summary="Send it back with a reason",
    responses=CONFLICT,
)
def post_reject(uow: Approves, clock: ClockDep, body: ReasonInput) -> OpeningState:
    reject_opening(uow, clock, body.reason)
    return _state(uow, clock)


@router.post(
    "/opening-balance/post",
    operation_id="postOpeningBalance",
    summary="Approve it. It becomes the first entry, and every due an open item, for good",
    responses=CONFLICT,
)
def post_post(uow: Approves, clock: ClockDep, billing: BillingDep) -> OpeningState:
    post_opening(uow, clock, billing.after_opening)
    return _state(uow, clock)


# Accounts


def account_values(one: AccountShown) -> dict[str, Any]:
    return {
        "id": one.account.id,
        "flat": one.flat,
        "party_name": one.party,
        "opened_on": one.account.opened_on,
        "closed_to_bills_on": one.account.closed_to_bills_on,
        "owed": one.owed,
        "advance": one.advance,
    }


@router.get(
    "/receivable-accounts",
    operation_id="listReceivableAccounts",
    summary="What each member owes",
)
def get_accounts(uow: Reads) -> ReceivableAccountList:
    found = list_accounts(uow)
    return ReceivableAccountList(
        items=[ReceivableAccountView(**account_values(one)) for one in found.items],
        owed=found.owed,
        advance=found.advance,
    )


@router.get(
    "/receivable-accounts/{account_id}",
    operation_id="getReceivableAccount",
    summary="Every unpaid due of one member, the oldest first",
)
def get_account(
    uow: Reads,
    account_id: uuid.UUID,
    also_paid: Annotated[
        bool, Query(description="Paid dues too, because they can still be corrected")
    ] = False,
) -> ReceivableAccountDetail:
    found = read_account(uow, account_id, also_paid=also_paid)
    heads = {one.head.id: one.head.name for one in list_heads(uow)}
    return ReceivableAccountDetail(
        **account_values(found.shown),
        open_items=[
            OpenItemView(
                id=item.id,
                source=item.source_type,
                source_id=item.source_id,
                reference=item.reference,
                due_on=item.due_on,
                original_due_on=item.original_due_on,
                interest_known=item.interest_known,
                total=item.total,
                unpaid=sum(due.unpaid for due in dues),
                components=[
                    ComponentView(
                        id=due.component.id,
                        kind=due.component.kind,
                        charge=heads.get(due.component.head_id) if due.component.head_id else None,
                        fund_id=due.component.fund_id,
                        amount=due.component.amount,
                        unpaid=due.unpaid,
                    )
                    for due in dues
                ],
            )
            for item, dues in found.items
        ],
        advances=[
            AdvanceView(
                id=one.advance.id,
                reference=one.advance.reference,
                fund_id=one.advance.fund_id,
                amount=one.advance.amount,
                left=one.left,
            )
            for one in found.advances
        ],
    )
