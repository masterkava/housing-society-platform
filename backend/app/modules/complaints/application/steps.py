"""What happens to a complaint after it was raised."""

import uuid
from collections.abc import Sequence
from datetime import date

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import FieldError, Invalid, NotFound, PermissionDenied
from app.core.events import publish
from app.core.records import Stale, get_row
from app.modules.access.public import names_of
from app.modules.complaints.application.common import (
    CONFIRMATION_LAPSED,
    MANAGE,
    UPDATE_OWN,
    WORK,
    ConfirmationLapsed,
    NobodyAssigned,
    NotNow,
    TooLate,
    Viewer,
    acts_of,
    allowed_time,
    assignee,
    holders,
    managers,
    nodes_of,
    require,
    residents,
    target_of,
    tell,
    watch,
    write,
)
from app.modules.complaints.application.reading import ComplaintDetail, detail, seen_complaint
from app.modules.complaints.domain.complaints import (
    CONFIRM_WITHIN,
    HOLD_AT_MOST,
    Act,
    Category,
    Entry,
    Outcome,
    Priority,
    Status,
    end_of,
)
from app.modules.complaints.infrastructure.tables import Complaint
from app.modules.people.public import accounts_of_parties
from app.modules.property.public import current_ownership
from app.shared.dates import india_date

# Of the office, and of whoever works on it


def _to_manage(
    uow: SocietyUnitOfWork, clock: Clock, act: Act, complaint_id: uuid.UUID
) -> Complaint:
    nodes_of(uow, clock, MANAGE)
    complaint = get_row(uow, Complaint, complaint_id, lock=True)
    uow.authorise(MANAGE, target_of(complaint))
    require(act, complaint)
    return complaint


def _to_work(uow: SocietyUnitOfWork, clock: Clock, act: Act, complaint_id: uuid.UUID) -> Complaint:
    """For the person who was given it, or for the office in their place."""
    nodes_of(uow, clock, WORK)
    complaint = get_row(uow, Complaint, complaint_id, lock=True)
    target = target_of(complaint)
    uow.authorise(WORK, target)
    if complaint.assignee_id != uow.context.actor.user_id and not uow.may(MANAGE, target):
        # Staff do not learn about complaints that are not theirs.
        raise NotFound
    require(act, complaint)
    return complaint


def assign_complaint(
    uow: SocietyUnitOfWork,
    clock: Clock,
    complaint_id: uuid.UUID,
    assignee_id: uuid.UUID,
    helper: str | None,
    note: str | None,
) -> ComplaintDetail:
    complaint = _to_manage(uow, clock, Act.ASSIGN, complaint_id)
    if assignee_id not in holders(uow, clock, WORK, complaint.node_id):
        message = "Complaints cannot be given to this person"
        raise Invalid(fields=[FieldError("body.assignee_id", "cannot_be_given", message)])
    before = complaint.assignee_id
    complaint.assignee_id, complaint.helper = assignee_id, helper
    complaint.status = Status.ASSIGNED
    write(uow, clock, complaint, Entry.ASSIGNED, note=note)
    if before != assignee_id:
        tell(uow, clock, complaint, "given", {assignee_id})
    who = names_of(uow, {assignee_id}).get(assignee_id, "")
    tell(
        uow,
        clock,
        complaint,
        "assigned",
        residents(uow, clock, complaint) - {assignee_id},
        {"who": f"{helper} ({who})" if helper else who},
    )
    return detail(uow, clock, complaint)


def start_work(
    uow: SocietyUnitOfWork, clock: Clock, complaint_id: uuid.UUID, note: str | None
) -> ComplaintDetail:
    complaint = _to_work(uow, clock, Act.START, complaint_id)
    if complaint.assignee_id is None:
        raise NobodyAssigned
    complaint.status = Status.IN_PROGRESS
    write(uow, clock, complaint, Entry.STARTED, note=note)
    tell(uow, clock, complaint, "started", residents(uow, clock, complaint))
    return detail(uow, clock, complaint)


def put_on_hold(
    uow: SocietyUnitOfWork, clock: Clock, complaint_id: uuid.UUID, reason: str, until: date
) -> ComplaintDetail:
    """The wait has a last day, after which the complaint counts as late."""
    complaint = _to_work(uow, clock, Act.HOLD, complaint_id)
    today = india_date(clock.now())
    if until < today:
        raise Invalid(fields=[FieldError("body.until", "in_the_past", "Choose a later day")])
    if until > today + HOLD_AT_MOST:
        raise Invalid(fields=[FieldError("body.until", "too_far", "Choose an earlier day")])
    complaint.status = Status.ON_HOLD
    if end_of(until) > complaint.due_at:
        complaint.due_at = end_of(until)
        watch(uow, clock, complaint)
    write(uow, clock, complaint, Entry.HELD, note=reason, until=until)
    day = f"{until.day} {until:%B %Y}"
    people = residents(uow, clock, complaint)
    tell(uow, clock, complaint, "held", people, {"day": day, "note": reason})
    return detail(uow, clock, complaint)


def resolve_complaint(
    uow: SocietyUnitOfWork,
    clock: Clock,
    complaint_id: uuid.UUID,
    note: str,
    photos: Sequence[uuid.UUID],
) -> ComplaintDetail:
    """The resident is asked whether it is put right. Without an answer it closes by itself."""
    complaint = _to_work(uow, clock, Act.RESOLVE, complaint_id)
    now = clock.now()
    complaint.status, complaint.resolved_at = Status.RESOLVED, now
    write(uow, clock, complaint, Entry.RESOLVED, note=note, photos=photos)
    publish(
        uow,
        CONFIRMATION_LAPSED,
        ConfirmationLapsed(complaint_id=complaint.id, resolved_at=now),
        clock,
        not_before=now + CONFIRM_WITHIN,
    )
    tell(uow, clock, complaint, "resolved", residents(uow, clock, complaint))
    return detail(uow, clock, complaint)


def close_complaint(
    uow: SocietyUnitOfWork, clock: Clock, complaint_id: uuid.UUID, reason: str
) -> ComplaintDetail:
    """Without work on it, for example because it is not the society's matter. Or when it was put
    right and nobody is left who could confirm it."""
    complaint = _to_manage(uow, clock, Act.CLOSE, complaint_id)
    done = complaint.status == Status.RESOLVED
    _end(clock, complaint, Outcome.DONE if done else Outcome.DECLINED)
    write(uow, clock, complaint, Entry.CLOSED, note=reason)
    tell(uow, clock, complaint, "declined", residents(uow, clock, complaint), {"note": reason})
    return detail(uow, clock, complaint)


def _end(clock: Clock, complaint: Complaint, outcome: Outcome) -> None:
    complaint.status, complaint.outcome = Status.CLOSED, outcome
    complaint.closed_at = clock.now()


def change_complaint(
    uow: SocietyUnitOfWork,
    clock: Clock,
    complaint_id: uuid.UUID,
    based_on: int,
    category: Category,
    priority: Priority,
) -> ComplaintDetail:
    """The office puts it under the right heading. The time allowed follows."""
    complaint = _to_manage(uow, clock, Act.CHANGE, complaint_id)
    if complaint.version != based_on:
        raise Stale
    if (complaint.category, complaint.priority) == (category, priority):
        return detail(uow, clock, complaint)
    complaint.category, complaint.priority = category, priority
    if complaint.status != Status.ON_HOLD:
        complaint.due_at = complaint.counted_from + allowed_time(uow, category, priority)
        watch(uow, clock, complaint)
    write(uow, clock, complaint, Entry.CHANGED)
    return detail(uow, clock, complaint)


# Of the residents


def _to_answer(
    uow: SocietyUnitOfWork, clock: Clock, act: Act, complaint_id: uuid.UUID
) -> tuple[Complaint, Viewer]:
    uow.authorise(UPDATE_OWN)
    complaint, viewer = seen_complaint(uow, clock, complaint_id, lock=True)
    if act not in acts_of(uow, clock, complaint, viewer):
        # Whether the person may never do this, or only not now.
        require(act, complaint)
        by_residents = {Act.CONFIRM, Act.WITHDRAW, Act.REOPEN}
        if act in by_residents and (viewer.concerned or viewer.manages):
            raise TooLate if act is Act.REOPEN else NotNow
        raise PermissionDenied
    return complaint, viewer


def comment(
    uow: SocietyUnitOfWork,
    clock: Clock,
    complaint_id: uuid.UUID,
    text: str,
    photos: Sequence[uuid.UUID],
    *,
    internal: bool,
) -> ComplaintDetail:
    act = Act.NOTE if internal else Act.COMMENT
    complaint, viewer = _to_answer(uow, clock, act, complaint_id)
    write(uow, clock, complaint, Entry.COMMENT, note=text, internal=internal, photos=photos)
    works = assignee(uow, clock, complaint) - {uow.context.actor.user_id}
    people = works or managers(uow, clock, complaint)
    if not internal and (viewer.manages or viewer.works):
        people = people | residents(uow, clock, complaint)
    tell(uow, clock, complaint, "comment", people)
    return detail(uow, clock, complaint)


def confirm_complaint(
    uow: SocietyUnitOfWork, clock: Clock, complaint_id: uuid.UUID, rating: int, note: str | None
) -> ComplaintDetail:
    """The resident says that it is put right, and how well."""
    complaint, _ = _to_answer(uow, clock, Act.CONFIRM, complaint_id)
    if complaint.status == Status.RESOLVED:
        _end(clock, complaint, Outcome.DONE)
    complaint.rating = rating
    write(uow, clock, complaint, Entry.CONFIRMED, note=note, rating=rating)
    return detail(uow, clock, complaint)


def reopen_complaint(
    uow: SocietyUnitOfWork,
    clock: Clock,
    complaint_id: uuid.UUID,
    reason: str,
    photos: Sequence[uuid.UUID],
) -> ComplaintDetail:
    """It was not put right after all. The time allowed starts again."""
    complaint, viewer = _to_answer(uow, clock, Act.REOPEN, complaint_id)
    now, allowed = clock.now(), allowed_time(uow, complaint.category, complaint.priority)
    complaint.status, complaint.counted_from = Status.REOPENED, now
    complaint.due_at = now + allowed
    complaint.escalated_at = complaint.resolved_at = complaint.closed_at = None
    complaint.outcome = complaint.rating = None
    watch(uow, clock, complaint)
    write(uow, clock, complaint, Entry.REOPENED, note=reason, photos=photos)
    people = managers(uow, clock, complaint) | assignee(uow, clock, complaint)
    if not viewer.concerned:
        people |= residents(uow, clock, complaint)
    tell(uow, clock, complaint, "reopened", people, {"note": reason})
    return detail(uow, clock, complaint)


def withdraw_complaint(
    uow: SocietyUnitOfWork, clock: Clock, complaint_id: uuid.UUID, reason: str | None
) -> ComplaintDetail:
    complaint, _ = _to_answer(uow, clock, Act.WITHDRAW, complaint_id)
    works = assignee(uow, clock, complaint)
    _end(clock, complaint, Outcome.WITHDRAWN)
    write(uow, clock, complaint, Entry.WITHDRAWN, note=reason)
    tell(uow, clock, complaint, "withdrawn", works or managers(uow, clock, complaint))
    return detail(uow, clock, complaint)


def share_with_owner(
    uow: SocietyUnitOfWork, clock: Clock, complaint_id: uuid.UUID
) -> ComplaintDetail:
    """Only the person who raised it decides this. The owners of today see it, not later ones."""
    complaint, _ = _to_answer(uow, clock, Act.SHARE, complaint_id)
    ownership = current_ownership(uow, clock, complaint.unit_id) if complaint.unit_id else None
    if ownership is None:
        raise NotNow
    complaint.tenure_id = ownership.tenure_id
    write(uow, clock, complaint, Entry.SHARED)
    tell(uow, clock, complaint, "shared", accounts_of_parties(uow, ownership.owners))
    return detail(uow, clock, complaint)
