"""Complaints: for the residents, for whoever works on them, and for the office."""

import uuid
from typing import Annotated, Any

from fastapi import Depends

from app.core.database import SocietyUnitOfWork
from app.core.fields import Cursor, Limit, Search
from app.core.http import (
    ClockDep,
    IdempotentCommand,
    in_society,
    problem_responses,
    society_router,
)
from app.modules.complaints.api.schemas import (
    AssigneeList,
    AssigneeView,
    AssignInput,
    CategoryCount,
    CommentInput,
    ComplaintChange,
    ComplaintCounts,
    ComplaintEntry,
    ComplaintFields,
    ComplaintInput,
    ComplaintList,
    ComplaintReason,
    ComplaintRuleInput,
    ComplaintRules,
    ComplaintRuleView,
    ComplaintSummary,
    ComplaintView,
    ConfirmInput,
    HoldInput,
    MyComplaintInput,
    PhotoLink,
    PhotoLinks,
    PhotoView,
    ReopenInput,
    ResolveInput,
    StartInput,
    WithdrawInput,
)
from app.modules.complaints.application import steps
from app.modules.complaints.application.common import (
    MANAGE,
    MANAGE_RULES,
    READ,
    READ_OWN,
    UPDATE_OWN,
    WORK,
)
from app.modules.complaints.application.raising import (
    NewComplaint,
    office_target,
    raise_complaint,
    record_complaint,
)
from app.modules.complaints.application.reading import (
    ComplaintDetail,
    ComplaintFilter,
    ComplaintRow,
    Show,
    list_candidates,
    list_complaints,
    list_my_complaints,
    list_my_work,
    photos_to_open,
    read_complaint,
    summarise,
)
from app.modules.complaints.application.rules import list_rules, save_rule
from app.modules.complaints.domain.complaints import Category, Hours, reference
from app.modules.documents.public import FilesDep, link_to
from app.shared.pagination import DEFAULT_PAGE_SIZE, Page

router = society_router("complaints")
CONFLICT = problem_responses(409)
CREATED = problem_responses(409, 429)

Reads = Annotated[SocietyUnitOfWork, in_society(READ)]
Manages = Annotated[SocietyUnitOfWork, in_society(MANAGE)]
Works = Annotated[SocietyUnitOfWork, in_society(WORK)]
ReadsOwn = Annotated[SocietyUnitOfWork, in_society(READ_OWN)]
UpdatesOwn = Annotated[SocietyUnitOfWork, in_society(UPDATE_OWN)]
ManagesRules = Annotated[SocietyUnitOfWork, in_society(MANAGE_RULES)]
Once = Annotated[IdempotentCommand, Depends()]


def _summary(row: ComplaintRow) -> dict[str, Any]:
    one = row.complaint
    return {
        "id": one.id,
        "reference": reference(one.year, one.serial),
        "title": one.title,
        "category": one.category,
        "priority": one.priority,
        "place": one.place,
        "location": one.location,
        "unit_id": one.unit_id,
        "unit_label": row.unit_label,
        "node_id": one.node_id,
        "building": row.building,
        "status": one.status,
        "outcome": one.outcome,
        "assignee": row.assignee,
        "helper": one.helper,
        "due_at": one.due_at,
        "late": row.late,
        "escalated_at": one.escalated_at,
        "raised_at": one.created_at,
        "unread": row.unread,
    }


def _list(page: Page[ComplaintRow]) -> ComplaintList:
    return ComplaintList(
        items=[ComplaintSummary(**_summary(row)) for row in page.items],
        next_cursor=page.next_cursor,
    )


def _view(uow: SocietyUnitOfWork, found: ComplaintDetail) -> ComplaintView:
    one, names, me = found.row.complaint, found.names, uow.context.actor.user_id
    return ComplaintView(
        **_summary(found.row),
        version=one.version,
        details=one.details,
        raised_by=found.raised_by,
        by_office=one.by_office,
        assignee_id=one.assignee_id,
        shared_with_owner=one.occupancy_id is not None and one.tenure_id is not None,
        resolved_at=one.resolved_at,
        closed_at=one.closed_at,
        rating=one.rating,
        timeline=[
            ComplaintEntry.model_validate(
                {
                    "id": entry.id,
                    "kind": entry.kind,
                    "at": entry.created_at,
                    "by": names.get(entry.created_by) if entry.created_by else None,
                    "by_me": entry.created_by is not None and entry.created_by == me,
                    "note": entry.note,
                    "internal": entry.internal,
                    "assignee": names.get(entry.assignee_id) if entry.assignee_id else None,
                    "helper": entry.helper,
                    "until": entry.until,
                    "rating": entry.rating,
                    "photos": [PhotoView(id=photo.id) for photo in found.photos.get(entry.id, ())],
                }
            )
            for entry in found.timeline
        ],
        may=list(found.may),
    )


def _new(body: ComplaintFields, unit_id: uuid.UUID | None, node_id: uuid.UUID | None = None) -> Any:
    return NewComplaint(
        title=body.title,
        details=body.details,
        category=body.category,
        priority=body.priority,
        place=body.place,
        location=body.location,
        unit_id=unit_id,
        node_id=node_id,
        photos=body.photos,
    )


# For residents


@router.get(
    "/my-complaints",
    operation_id="listMyComplaints",
    summary="Those you raised, those of your home, and those shared with you as the owner",
)
def get_own_complaints(
    uow: ReadsOwn, clock: ClockDep, limit: Limit = DEFAULT_PAGE_SIZE, cursor: Cursor = None
) -> ComplaintList:
    return _list(list_my_complaints(uow, clock, limit=limit, cursor=cursor))


@router.post(
    "/my-complaints",
    status_code=201,
    operation_id="raiseComplaint",
    summary="Tell the society what is wrong, as a resident or an owner",
    responses=CREATED,
)
def post_own_complaint(
    uow: UpdatesOwn, clock: ClockDep, once: Once, body: MyComplaintInput
) -> ComplaintView:
    return once.run(
        uow,
        UPDATE_OWN,
        body,
        ComplaintView,
        lambda: _view(uow, raise_complaint(uow, clock, _new(body, body.unit_id))),
    )


@router.get(
    "/complaints/{complaint_id}",
    operation_id="getComplaint",
    summary="With its timeline, for whoever may see it",
)
def get_complaint(uow: ReadsOwn, clock: ClockDep, complaint_id: uuid.UUID) -> ComplaintView:
    return _view(uow, read_complaint(uow, clock, complaint_id))


@router.post(
    "/complaints/{complaint_id}/photo-links",
    operation_id="openComplaintPhotos",
    summary="An address for each photo, for some minutes",
)
def post_photo_links(
    uow: ReadsOwn, clock: ClockDep, files: FilesDep, complaint_id: uuid.UUID
) -> PhotoLinks:
    return PhotoLinks(
        items=[
            PhotoLink(id=photo_id, url=link_to(files, clock, file).url)
            for photo_id, file in photos_to_open(uow, clock, complaint_id)
        ]
    )


@router.post(
    "/complaints/{complaint_id}/comments",
    status_code=201,
    operation_id="commentOnComplaint",
    summary="Write to the other side",
    responses=CONFLICT,
)
def post_comment(
    uow: UpdatesOwn, clock: ClockDep, complaint_id: uuid.UUID, body: CommentInput
) -> ComplaintView:
    found = steps.comment(uow, clock, complaint_id, body.text, body.photos, internal=False)
    return _view(uow, found)


@router.post(
    "/complaints/{complaint_id}/confirm",
    operation_id="confirmComplaint",
    summary="It is put right. Say how well",
    responses=CONFLICT,
)
def post_confirm(
    uow: UpdatesOwn, clock: ClockDep, complaint_id: uuid.UUID, body: ConfirmInput
) -> ComplaintView:
    return _view(uow, steps.confirm_complaint(uow, clock, complaint_id, body.rating, body.note))


@router.post(
    "/complaints/{complaint_id}/reopen",
    operation_id="reopenComplaint",
    summary="It is not put right. Possible for 14 days",
    responses=CONFLICT,
)
def post_reopen(
    uow: UpdatesOwn, clock: ClockDep, complaint_id: uuid.UUID, body: ReopenInput
) -> ComplaintView:
    return _view(uow, steps.reopen_complaint(uow, clock, complaint_id, body.reason, body.photos))


@router.post(
    "/complaints/{complaint_id}/withdraw",
    operation_id="withdrawComplaint",
    summary="Nobody has to do anything any more",
    responses=CONFLICT,
)
def post_withdraw(
    uow: UpdatesOwn, clock: ClockDep, complaint_id: uuid.UUID, body: WithdrawInput
) -> ComplaintView:
    return _view(uow, steps.withdraw_complaint(uow, clock, complaint_id, body.reason))


@router.post(
    "/complaints/{complaint_id}/share",
    operation_id="shareComplaint",
    summary="Let the owner of the flat see it",
    responses=CONFLICT,
)
def post_share(uow: UpdatesOwn, clock: ClockDep, complaint_id: uuid.UUID) -> ComplaintView:
    return _view(uow, steps.share_with_owner(uow, clock, complaint_id))


# For whoever works on them


@router.get(
    "/my-complaint-work",
    operation_id="listMyComplaintWork",
    summary="Given to you and not finished, by the time they are due",
)
def get_work(
    uow: ReadsOwn, clock: ClockDep, limit: Limit = DEFAULT_PAGE_SIZE, cursor: Cursor = None
) -> ComplaintList:
    return _list(list_my_work(uow, clock, limit=limit, cursor=cursor))


@router.post(
    "/complaints/{complaint_id}/start",
    operation_id="startComplaintWork",
    summary="Work has begun",
    responses=CONFLICT,
)
def post_start(
    uow: Works, clock: ClockDep, complaint_id: uuid.UUID, body: StartInput
) -> ComplaintView:
    return _view(uow, steps.start_work(uow, clock, complaint_id, body.note))


@router.post(
    "/complaints/{complaint_id}/hold",
    operation_id="holdComplaint",
    summary="It has to wait, until a day that the resident is told",
    responses=CONFLICT,
)
def post_hold(
    uow: Works, clock: ClockDep, complaint_id: uuid.UUID, body: HoldInput
) -> ComplaintView:
    return _view(uow, steps.put_on_hold(uow, clock, complaint_id, body.reason, body.until))


@router.post(
    "/complaints/{complaint_id}/resolve",
    operation_id="resolveComplaint",
    summary="It is put right. The resident is asked",
    responses=CONFLICT,
)
def post_resolve(
    uow: Works, clock: ClockDep, complaint_id: uuid.UUID, body: ResolveInput
) -> ComplaintView:
    return _view(uow, steps.resolve_complaint(uow, clock, complaint_id, body.note, body.photos))


@router.post(
    "/complaints/{complaint_id}/notes",
    status_code=201,
    operation_id="addComplaintNote",
    summary="A note that residents do not see",
    responses=CONFLICT,
)
def post_note(
    uow: UpdatesOwn, clock: ClockDep, complaint_id: uuid.UUID, body: CommentInput
) -> ComplaintView:
    found = steps.comment(uow, clock, complaint_id, body.text, body.photos, internal=True)
    return _view(uow, found)


# For the office


@router.get(
    "/complaints",
    operation_id="listComplaints",
    summary="For the office. Open ones by the time they are due, finished ones newest first",
)
def get_complaints(
    uow: Reads,
    clock: ClockDep,
    show: Show = "active",
    category: Category | None = None,
    unit_id: uuid.UUID | None = None,
    late: bool = False,
    waiting: bool = False,
    mine: bool = False,
    q: Search = None,
    limit: Limit = DEFAULT_PAGE_SIZE,
    cursor: Cursor = None,
) -> ComplaintList:
    chosen = ComplaintFilter(show, category, unit_id, late, waiting, mine, q)
    return _list(list_complaints(uow, clock, chosen, limit=limit, cursor=cursor))


@router.post(
    "/complaints",
    status_code=201,
    operation_id="recordComplaint",
    summary="Write down what somebody told the office",
    responses=CREATED,
)
def post_complaint(
    uow: Manages, clock: ClockDep, once: Once, body: ComplaintInput
) -> ComplaintView:
    new = _new(body, body.unit_id, body.node_id)
    return once.run(
        uow,
        MANAGE,
        body,
        ComplaintView,
        lambda: _view(uow, record_complaint(uow, clock, new)),
        office_target(new),
    )


@router.get(
    "/complaint-counts", operation_id="countComplaints", summary="How many there are of each kind"
)
def get_counts(uow: Reads, clock: ClockDep) -> ComplaintCounts:
    found = summarise(uow, clock)
    return ComplaintCounts(
        active=found.active,
        waiting=found.waiting,
        late=found.late,
        on_hold=found.on_hold,
        to_confirm=found.to_confirm,
        mine=found.mine,
        by_category=[
            CategoryCount(category=category, count=found.by_category[category])
            for category in Category
            if category in found.by_category
        ],
    )


@router.get(
    "/complaint-assignees",
    operation_id="listComplaintAssignees",
    summary="Who can be given a complaint",
)
def get_assignees(uow: Manages, clock: ClockDep, node_id: uuid.UUID | None = None) -> AssigneeList:
    return AssigneeList(
        items=[AssigneeView.model_validate(one) for one in list_candidates(uow, clock, node_id)]
    )


@router.put(
    "/complaints/{complaint_id}",
    operation_id="updateComplaint",
    summary="Put it under the right heading. The time allowed follows",
    responses=CONFLICT,
)
def put_complaint(
    uow: Manages, clock: ClockDep, complaint_id: uuid.UUID, body: ComplaintChange
) -> ComplaintView:
    found = steps.change_complaint(
        uow, clock, complaint_id, body.version, body.category, body.priority
    )
    return _view(uow, found)


@router.post(
    "/complaints/{complaint_id}/assign",
    operation_id="assignComplaint",
    summary="Give it to somebody who answers for it",
    responses=CONFLICT,
)
def post_assign(
    uow: Manages, clock: ClockDep, complaint_id: uuid.UUID, body: AssignInput
) -> ComplaintView:
    found = steps.assign_complaint(
        uow, clock, complaint_id, body.assignee_id, body.helper, body.note
    )
    return _view(uow, found)


@router.post(
    "/complaints/{complaint_id}/close",
    operation_id="closeComplaint",
    summary="Without work on it, or without an answer of the resident",
    responses=CONFLICT,
)
def post_close(
    uow: Manages, clock: ClockDep, complaint_id: uuid.UUID, body: ComplaintReason
) -> ComplaintView:
    return _view(uow, steps.close_complaint(uow, clock, complaint_id, body.reason))


@router.get(
    "/complaint-rules",
    operation_id="listComplaintRules",
    summary="How long each kind may take, and who gets it",
)
def get_rules(uow: Reads, clock: ClockDep) -> ComplaintRules:
    return ComplaintRules(
        items=[ComplaintRuleView.model_validate(rule) for rule in list_rules(uow, clock)]
    )


@router.put(
    "/complaint-rules",
    operation_id="saveComplaintRule",
    summary="Decide it for one kind. Complaints that were raised already keep their time",
    responses=CONFLICT,
)
def put_rule(uow: ManagesRules, clock: ClockDep, body: ComplaintRuleInput) -> ComplaintRules:
    hours = Hours(body.normal_hours, body.urgent_hours)
    found = save_rule(uow, clock, body.category, body.version, hours, body.assignee_id)
    return ComplaintRules(items=[ComplaintRuleView.model_validate(rule) for rule in found])
