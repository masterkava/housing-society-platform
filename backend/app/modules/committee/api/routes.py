"""The committee: its terms, who holds which office, and what every member may see."""

import uuid
from typing import Annotated

from app.core.database import SocietyUnitOfWork
from app.core.http import ClockDep, in_society, problem_responses, society_router
from app.modules.committee.api.schemas import (
    CommitteeRecords,
    CommitteeView,
    DecisionInput,
    EndHoldingInput,
    HoldingInput,
    HoldingView,
    OfficeHolderView,
    TermInput,
    TermUpdate,
    TermView,
)
from app.modules.committee.application.offices import (
    DECIDE_HOLDING,
    END_HOLDING,
    MANAGE_TERMS,
    PROPOSE_HOLDING,
    READ_COMMITTEE,
    READ_HOLDINGS,
    NewHolding,
    TermDetails,
    add_term,
    change_term,
    decide_holding,
    end_holding,
    list_holdings,
    propose_holding,
    read_committee,
)
from app.shared.dates import india_date

router = society_router("committee")
CONFLICT = problem_responses(409)


@router.get("/committee", operation_id="getCommittee", summary="Who is in office today")
def get_committee(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_COMMITTEE)], clock: ClockDep
) -> CommitteeView:
    found = read_committee(uow, clock)
    today = india_date(clock.now())
    term = next((row for row in found.terms if row.starts_on <= today), None)
    return CommitteeView(
        in_office_since=term.starts_on if term else None,
        planned_end=term.planned_end if term else None,
        holders=[
            OfficeHolderView(
                office=row.office,
                kind=row.kind,
                display_name=found.people[row.party_id].display_name,
                since=row.period.lower,
                until=row.period.upper,
            )
            for row in found.holdings
        ],
    )


def _records(uow: SocietyUnitOfWork) -> CommitteeRecords:
    found = list_holdings(uow)
    return CommitteeRecords(
        terms=[TermView.model_validate(row) for row in found.terms],
        holdings=[
            HoldingView(
                id=row.id,
                term_id=row.term_id,
                party_id=found.people[row.party_id].id,
                display_name=found.people[row.party_id].display_name,
                signs_in=row.party_id in found.signing_in,
                office=row.office,
                kind=row.kind,
                status=row.status,
                since=row.period.lower,
                until=row.period.upper,
                reason=row.reason,
                end_reason=row.end_reason,
                proposed_by_me=row.created_by == uow.context.actor.user_id,
            )
            for row in found.holdings
        ],
    )


@router.get(
    "/office-holdings",
    operation_id="listOfficeHoldings",
    summary="All committees, with proposals and past office holders",
)
def get_holdings(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_HOLDINGS)],
) -> CommitteeRecords:
    return _records(uow)


@router.post(
    "/committee-terms",
    status_code=201,
    operation_id="createCommitteeTerm",
    summary="Record a new committee",
    responses=CONFLICT,
)
def post_term(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE_TERMS)], clock: ClockDep, body: TermInput
) -> TermView:
    return TermView.model_validate(add_term(uow, clock, TermDetails(**body.model_dump())))


@router.put(
    "/committee-terms/{term_id}",
    operation_id="updateCommitteeTerm",
    summary="Correct its dates or its document",
    responses=CONFLICT,
)
def put_term(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE_TERMS)],
    clock: ClockDep,
    term_id: uuid.UUID,
    body: TermUpdate,
) -> TermView:
    new = TermDetails(**body.model_dump(exclude={"version"}))
    return TermView.model_validate(change_term(uow, clock, term_id, body.version, new))


@router.post(
    "/office-holdings",
    status_code=204,
    operation_id="proposeOfficeHolder",
    summary="Propose somebody for an office. The first ones of a new society start at once",
    responses=CONFLICT,
)
def post_holding(
    uow: Annotated[SocietyUnitOfWork, in_society(PROPOSE_HOLDING)],
    clock: ClockDep,
    body: HoldingInput,
) -> None:
    propose_holding(uow, clock, NewHolding(**body.model_dump()))


@router.post(
    "/office-holdings/{holding_id}/approve",
    status_code=204,
    operation_id="approveOfficeHolder",
    summary="Agree. A predecessor's time ends on the first day of the new holder",
    responses=CONFLICT,
)
def post_approve_holding(
    uow: Annotated[SocietyUnitOfWork, in_society(DECIDE_HOLDING)],
    clock: ClockDep,
    holding_id: uuid.UUID,
    body: DecisionInput,
) -> None:
    decide_holding(uow, clock, holding_id, approve=True, reason=body.reason)


@router.post(
    "/office-holdings/{holding_id}/reject",
    status_code=204,
    operation_id="rejectOfficeHolder",
    summary="Refuse the proposal",
    responses=CONFLICT,
)
def post_reject_holding(
    uow: Annotated[SocietyUnitOfWork, in_society(DECIDE_HOLDING)],
    clock: ClockDep,
    holding_id: uuid.UUID,
    body: DecisionInput,
) -> None:
    decide_holding(uow, clock, holding_id, approve=False, reason=body.reason)


@router.post(
    "/office-holdings/{holding_id}/end",
    status_code=204,
    operation_id="endOfficeHolding",
    summary="End an office, or withdraw a proposal",
    responses=CONFLICT,
)
def post_end_holding(
    uow: Annotated[SocietyUnitOfWork, in_society(END_HOLDING)],
    clock: ClockDep,
    holding_id: uuid.UUID,
    body: EndHoldingInput,
) -> None:
    end_holding(uow, clock, holding_id, body.on, body.reason)
