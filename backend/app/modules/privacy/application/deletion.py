"""Who decides that old data goes, and the nightly round that deletes it (ADR-053)."""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from app.core.access import DenyAll
from app.core.clock import Clock
from app.core.context import SYSTEM, SocietyContext
from app.core.database import Database, SocietyUnitOfWork
from app.core.errors import Conflict, PermissionDenied
from app.core.events import EnterSociety, EventPayload, Queue, Received, SocietyEvent, publish
from app.core.logging import get_logger
from app.core.paging import id_from_cursor
from app.core.records import get_row
from app.core.retention import OldRecords
from app.modules.access.public import names_of
from app.modules.audit.public import record_audit
from app.modules.identity.public import require_recent_second_factor
from app.modules.privacy.domain.retention import (
    SUGGESTED_DAYS,
    OldKind,
    RuleStatus,
    next_night,
)
from app.modules.privacy.infrastructure.tables import DeletionRule, DeletionRun
from app.shared.dates import india_date
from app.shared.identifiers import new_id
from app.shared.pagination import Page, encode_cursor

READ = "privacy.deletion.read"
PROPOSE = "privacy.deletion.propose"
APPROVE = "privacy.deletion.approve"
STOP = "privacy.deletion.stop"

# Records in one transaction, and transactions in one night. The rest waits for the next night.
BATCH, BATCHES = 500, 200

log = get_logger(__name__)


class AlreadyProposed(Conflict):
    code = "privacy.already_proposed"
    title = "Another period is waiting for a decision"


class NotOpen(Conflict):
    code = "privacy.not_open"
    title = "This was decided or stopped in the meantime"


class SecondPersonNeeded(PermissionDenied):
    code = "privacy.second_person_needed"
    title = "Somebody other than the person who proposed it must decide"


class DeletionDue(EventPayload):
    rule_id: uuid.UUID
    round_at: datetime


DELETION_DUE = SocietyEvent("privacy.deletion_due.v1", DeletionDue, Queue.BULK)

type Offers = Mapping[str, OldRecords]


def offers(kinds: Sequence[OldRecords]) -> Offers:
    found = {one.kind: one for one in kinds}
    if found.keys() != set(OldKind):
        raise ValueError("Every kind needs exactly one module that knows its records")
    return found


# Deciding


@dataclass(frozen=True)
class KindShown:
    kind: OldKind
    active: DeletionRule | None
    proposed: DeletionRule | None
    # The period that `older` counts with: the proposed one, else the active or suggested one.
    counted_days: int
    older: int
    last_round_at: datetime | None


@dataclass(frozen=True)
class RulesShown:
    kinds: Sequence[KindShown]
    names: Mapping[uuid.UUID, str]


def active_days(uow: SocietyUnitOfWork) -> dict[OldKind, int]:
    """For the notice. Everybody may know how long their data stays."""
    return {OldKind(row.kind): row.days for row in _open_rules(uow) if row.status == "active"}


def _open_rules(uow: SocietyUnitOfWork) -> Sequence[DeletionRule]:
    return uow.session.scalars(
        select(DeletionRule).where(
            DeletionRule.society_id == uow.society_id,
            DeletionRule.status.in_([RuleStatus.PROPOSED, RuleStatus.ACTIVE]),
        )
    ).all()


def read_rules(uow: SocietyUnitOfWork, clock: Clock, old: Offers) -> RulesShown:
    uow.authorise(READ)
    rules = {(row.kind, row.status): row for row in _open_rules(uow)}
    rounds = {
        row.rule_id: row.last
        for row in uow.session.execute(
            select(DeletionRun.rule_id, func.max(DeletionRun.finished_at).label("last"))
            .where(DeletionRun.society_id == uow.society_id)
            .group_by(DeletionRun.rule_id)
        )
    }
    kinds = []
    for kind in OldKind:
        active, proposed = (
            rules.get((kind, status)) for status in (RuleStatus.ACTIVE, RuleStatus.PROPOSED)
        )
        rule = proposed or active
        days = rule.days if rule else SUGGESTED_DAYS[kind]
        older = old[kind].count(uow, clock.now() - timedelta(days=days))
        last = rounds.get(active.id) if active else None
        kinds.append(KindShown(kind, active, proposed, days, older, last))
    people = {one for row in rules.values() for one in (row.proposed_by, row.decided_by)}
    return RulesShown(kinds, names_of(uow, people))


def propose_rule(
    uow: SocietyUnitOfWork, clock: Clock, kind: OldKind, days: int, advice: str
) -> None:
    uow.authorise(PROPOSE)
    uow.lock("privacy.deletion")
    if any(row.kind == kind and row.status == RuleStatus.PROPOSED for row in _open_rules(uow)):
        raise AlreadyProposed
    person = uow.context.actor.user_id
    if person is None:
        raise PermissionDenied
    row = DeletionRule(
        id=new_id(),
        society_id=uow.society_id,
        kind=kind,
        days=days,
        advice=advice,
        status=RuleStatus.PROPOSED,
        proposed_at=clock.now(),
        proposed_by=person,
    )
    uow.session.add(row)
    uow.session.flush()
    _audit(uow, clock, "proposed", row, advice)


def decide_rule(
    uow: SocietyUnitOfWork, clock: Clock, rule_id: uuid.UUID, *, refusal: str | None
) -> None:
    """Without a refusal it is approved. The first round comes in the next night."""
    uow.authorise(APPROVE)
    if refusal is None:
        # What is deleted never comes back.
        require_recent_second_factor(uow, clock)
    uow.lock("privacy.deletion")
    row = get_row(uow, DeletionRule, rule_id, lock=True)
    if row.status != RuleStatus.PROPOSED:
        raise NotOpen
    person, now = uow.context.actor.user_id, clock.now()
    if person == row.proposed_by:
        raise SecondPersonNeeded
    if refusal is not None:
        _end(uow, clock, row, RuleStatus.REFUSED, refusal)
        return
    for other in _open_rules(uow):
        if other.kind == row.kind and other.status == RuleStatus.ACTIVE:
            other.status, other.ended_at, other.ended_by = RuleStatus.REPLACED, now, person
    uow.session.flush()
    row.status, row.decided_at, row.decided_by = RuleStatus.ACTIVE, now, person
    _plan(uow, clock, row)
    uow.session.flush()
    _audit(uow, clock, "approved", row, row.advice)


def stop_rule(uow: SocietyUnitOfWork, clock: Clock, rule_id: uuid.UUID, reason: str) -> None:
    """One person is enough, because keeping data can still be changed later."""
    uow.authorise(STOP)
    row = get_row(uow, DeletionRule, rule_id, lock=True)
    if row.status not in (RuleStatus.PROPOSED, RuleStatus.ACTIVE):
        raise NotOpen
    _end(uow, clock, row, RuleStatus.STOPPED, reason)


def _end(
    uow: SocietyUnitOfWork, clock: Clock, row: DeletionRule, status: RuleStatus, reason: str
) -> None:
    row.status, row.end_reason = status, reason
    row.ended_at, row.ended_by = clock.now(), uow.context.actor.user_id
    uow.session.flush()
    _audit(uow, clock, status, row, reason)


def _audit(uow: SocietyUnitOfWork, clock: Clock, what: str, row: DeletionRule, reason: str) -> None:
    record_audit(
        uow,
        clock,
        action=f"privacy.deletion.{what}",
        object_type="privacy.deletion_rule",
        object_id=row.id,
        reason=f"{row.kind}, {row.days} days: {reason}",
    )


def list_runs(
    uow: SocietyUnitOfWork, *, limit: int, cursor: str | None = None
) -> Page[DeletionRun]:
    """The nights on which something was deleted, the latest first."""
    uow.authorise(READ)
    query = select(DeletionRun).where(
        DeletionRun.society_id == uow.society_id, DeletionRun.removed > 0
    )
    if cursor is not None:
        query = query.where(DeletionRun.id < id_from_cursor(cursor))
    rows = uow.session.scalars(query.order_by(DeletionRun.id.desc()).limit(limit + 1)).all()
    page = rows[:limit]
    return Page(page, encode_cursor(page[-1].id) if len(rows) > limit else None)


# Deleting


def _plan(uow: SocietyUnitOfWork, clock: Clock, row: DeletionRule) -> None:
    row.next_round_at = next_night(clock.now())
    due = DeletionDue(rule_id=row.id, round_at=row.next_round_at)
    publish(uow, DELETION_DUE, due, clock, not_before=row.next_round_at)


class Deleter:
    """One round for one rule. Each round plans the next one, so no scheduler is needed.

    It deletes with a connection of the `retention` role, the only one that can.
    """

    def __init__(self, clock: Clock, old: Offers, database: Database | None) -> None:
        self._clock = clock
        self._old = old
        self._database = database

    def run(self, enter: EnterSociety, event: Received[DeletionDue]) -> None:
        with enter() as uow:
            rule, society_id = self._current(uow, event), uow.society_id
        if rule is None:
            return
        if self._database is None:
            raise RuntimeError("This process has no credential of the role `retention`")
        context = SocietyContext(society_id, SYSTEM, str(event.event_id))
        before = self._clock.now() - timedelta(days=rule.days)
        for _ in range(BATCHES):
            with self._database.society_transaction(context, DenyAll()) as uow:
                removed = self._old[rule.kind].delete(uow, before, BATCH)
                self._record(uow, rule, before, removed)
            if removed < BATCH:
                break
        with enter() as uow:
            self._continue(uow, event)

    def give_up(self, uow: SocietyUnitOfWork, event: Received[DeletionDue]) -> None:
        """The failure is in the log and raises an alert. The next night tries again."""
        self._continue(uow, event)

    def _current(
        self, uow: SocietyUnitOfWork, event: Received[DeletionDue], *, lock: bool = False
    ) -> DeletionRule | None:
        """The rule, unless it was stopped or this round is already done."""
        rule = get_row(uow, DeletionRule, event.payload.rule_id, lock=lock)
        due = rule.status == RuleStatus.ACTIVE and rule.next_round_at == event.payload.round_at
        return rule if due else None

    def _continue(self, uow: SocietyUnitOfWork, event: Received[DeletionDue]) -> None:
        rule = self._current(uow, event, lock=True)
        if rule is not None:
            _plan(uow, self._clock, rule)

    def _record(
        self, uow: SocietyUnitOfWork, rule: DeletionRule, before: datetime, removed: int
    ) -> None:
        now = self._clock.now()
        new = insert(DeletionRun).values(
            id=new_id(),
            society_id=uow.society_id,
            rule_id=rule.id,
            kind=rule.kind,
            on_day=india_date(now),
            older_than=before,
            removed=removed,
            finished_at=now,
        )
        uow.session.execute(
            new.on_conflict_do_update(
                index_elements=["society_id", "rule_id", "on_day"],
                set_={
                    "removed": DeletionRun.removed + new.excluded.removed,
                    "finished_at": new.excluded.finished_at,
                },
            )
        )
        if removed:
            log.info("old_data_deleted", kind=rule.kind, removed=removed)
