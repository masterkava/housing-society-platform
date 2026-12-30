"""Personal data: the notice, what people agreed to, and how long old data stays."""

import uuid
from typing import Annotated

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.fields import Cursor, Limit
from app.core.http import ClockDep, in_society, problem_responses, society_router
from app.modules.privacy.api.dependencies import OldDep
from app.modules.privacy.api.schemas import (
    ActiveRuleView,
    ConsentPage,
    ConsentView,
    DeletedAfter,
    DeletionKindView,
    DeletionRuleInput,
    DeletionRulesView,
    DeletionRunPage,
    DeletionRunView,
    NoticeSeenInput,
    PrivacyNoticeView,
    ProposedRuleView,
    ReasonInput,
)
from app.modules.privacy.application import deletion, notice
from app.modules.privacy.application.deletion import KindShown, Offers, RulesShown
from app.modules.privacy.domain.retention import LEAST_DAYS, MOST_DAYS, SUGGESTED_DAYS
from app.shared.pagination import DEFAULT_PAGE_SIZE

router = society_router("privacy")
CONFLICT = problem_responses(409)

Approves = Annotated[SocietyUnitOfWork, in_society(deletion.APPROVE)]


@router.get(
    "/privacy-notice",
    operation_id="getPrivacyNotice",
    summary="Which notice about personal data applies, and what is deleted after how long",
)
def get_privacy_notice(
    uow: Annotated[SocietyUnitOfWork, in_society(notice.READ_OWN)],
) -> PrivacyNoticeView:
    found = notice.read_notice(uow)
    return PrivacyNoticeView(
        version=found.version,
        seen_at=found.seen_at,
        deleted_after=[DeletedAfter(kind=k, days=d) for k, d in found.deleted_after.items()],
    )


@router.post(
    "/privacy-notice/seen",
    status_code=204,
    operation_id="confirmPrivacyNotice",
    summary="Record that you have read it",
    responses=CONFLICT,
)
def post_notice_seen(
    uow: Annotated[SocietyUnitOfWork, in_society(notice.UPDATE_OWN)],
    clock: ClockDep,
    body: NoticeSeenInput,
) -> None:
    notice.confirm_notice(uow, clock, body.version)


@router.get(
    "/consent-records",
    operation_id="listConsentRecords",
    summary="Who read the notice and who agreed to what, the latest first",
)
def get_consents(
    uow: Annotated[SocietyUnitOfWork, in_society(notice.READ_CONSENTS)],
    limit: Limit = DEFAULT_PAGE_SIZE,
    cursor: Cursor = None,
) -> ConsentPage:
    found = notice.list_decisions(uow, limit=limit, cursor=cursor)
    return ConsentPage(
        items=[ConsentView.model_validate(row) for row in found.page.items],
        next_cursor=found.page.next_cursor,
        notice_version=found.notice_version,
        people=found.people,
        informed=found.informed,
    )


def _kind(uow: SocietyUnitOfWork, shown: RulesShown, one: KindShown) -> DeletionKindView:
    names, active, proposed = shown.names, one.active, one.proposed
    return DeletionKindView(
        kind=one.kind,
        suggested_days=SUGGESTED_DAYS[one.kind],
        active=active
        and ActiveRuleView(
            id=active.id,
            days=active.days,
            advice=active.advice,
            proposed_by=names.get(active.proposed_by),
            decided_by=names.get(active.decided_by) if active.decided_by else None,
            decided_at=active.decided_at,
            next_round_at=active.next_round_at,
            last_round_at=one.last_round_at,
        ),
        proposed=proposed
        and ProposedRuleView(
            id=proposed.id,
            days=proposed.days,
            advice=proposed.advice,
            proposed_by=names.get(proposed.proposed_by),
            proposed_by_me=proposed.proposed_by == uow.context.actor.user_id,
            proposed_at=proposed.proposed_at,
        ),
        counted_days=one.counted_days,
        older=one.older,
    )


def _rules(uow: SocietyUnitOfWork, clock: Clock, old: Offers) -> DeletionRulesView:
    shown = deletion.read_rules(uow, clock, old)
    return DeletionRulesView(
        least_days=LEAST_DAYS,
        most_days=MOST_DAYS,
        items=[_kind(uow, shown, one) for one in shown.kinds],
    )


@router.get(
    "/deletion-rules",
    operation_id="listDeletionRules",
    summary="How long each kind of old data stays",
)
def get_deletion_rules(
    uow: Annotated[SocietyUnitOfWork, in_society(deletion.READ)], clock: ClockDep, old: OldDep
) -> DeletionRulesView:
    return _rules(uow, clock, old)


@router.post(
    "/deletion-rules",
    status_code=201,
    operation_id="proposeDeletionRule",
    summary="Propose that one kind of old data is deleted by itself. The Chairman decides",
    responses=CONFLICT,
)
def post_deletion_rule(
    uow: Annotated[SocietyUnitOfWork, in_society(deletion.PROPOSE)],
    clock: ClockDep,
    old: OldDep,
    body: DeletionRuleInput,
) -> DeletionRulesView:
    deletion.propose_rule(uow, clock, body.kind, body.days, body.advice)
    return _rules(uow, clock, old)


@router.post(
    "/deletion-rules/{rule_id}/approve",
    operation_id="approveDeletionRule",
    summary="Agree. The first round comes in the next night",
    responses=CONFLICT,
)
def post_approve_rule(
    uow: Approves, clock: ClockDep, old: OldDep, rule_id: uuid.UUID
) -> DeletionRulesView:
    deletion.decide_rule(uow, clock, rule_id, refusal=None)
    return _rules(uow, clock, old)


@router.post(
    "/deletion-rules/{rule_id}/refuse",
    operation_id="refuseDeletionRule",
    summary="Refuse it. Nothing changes",
    responses=CONFLICT,
)
def post_refuse_rule(
    uow: Approves, clock: ClockDep, old: OldDep, rule_id: uuid.UUID, body: ReasonInput
) -> DeletionRulesView:
    deletion.decide_rule(uow, clock, rule_id, refusal=body.reason)
    return _rules(uow, clock, old)


@router.post(
    "/deletion-rules/{rule_id}/stop",
    operation_id="stopDeletionRule",
    summary="Delete nothing more of this kind, or withdraw the proposal",
    responses=CONFLICT,
)
def post_stop_rule(
    uow: Annotated[SocietyUnitOfWork, in_society(deletion.STOP)],
    clock: ClockDep,
    old: OldDep,
    rule_id: uuid.UUID,
    body: ReasonInput,
) -> DeletionRulesView:
    deletion.stop_rule(uow, clock, rule_id, body.reason)
    return _rules(uow, clock, old)


@router.get(
    "/deletion-runs",
    operation_id="listDeletionRuns",
    summary="What was deleted, the latest night first",
)
def get_deletion_runs(
    uow: Annotated[SocietyUnitOfWork, in_society(deletion.READ)],
    limit: Limit = DEFAULT_PAGE_SIZE,
    cursor: Cursor = None,
) -> DeletionRunPage:
    page = deletion.list_runs(uow, limit=limit, cursor=cursor)
    return DeletionRunPage(
        items=[DeletionRunView.model_validate(row) for row in page.items],
        next_cursor=page.next_cursor,
    )
