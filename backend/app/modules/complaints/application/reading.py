"""Lists of complaints, and one in full, for whoever may see them."""

import uuid
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from sqlalchemy import ColumnElement, Select, and_, func, or_, select, true, tuple_

from app.core.access import Scope
from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import FieldError, Invalid, NotFound
from app.core.fields import contains
from app.core.paging import id_from_cursor, key_from_cursor
from app.core.records import get_row
from app.modules.access.public import my_nodes, names_of
from app.modules.complaints.application.common import (
    MANAGE,
    READ,
    READ_OWN,
    SOURCE,
    WORK,
    Viewer,
    acts_of,
    holders,
    nodes_of,
    viewer_of,
    whose,
)
from app.modules.complaints.domain.complaints import ACTIVE, WAITING, Act, Category, Status
from app.modules.complaints.infrastructure.tables import (
    Complaint,
    ComplaintEvent,
    ComplaintPhoto,
)
from app.modules.documents.public import StoredFile, known_files
from app.modules.notifications.public import mark_source_read, unread_sources
from app.modules.society.public import known_units, present_nodes
from app.shared.pagination import Page, encode_cursor, encode_key_cursor

type Show = Literal["active", "resolved", "closed"]


@dataclass(frozen=True)
class ComplaintRow:
    complaint: Complaint
    unit_label: str | None
    building: str | None
    assignee: str | None
    late: bool
    unread: bool


@dataclass(frozen=True)
class ComplaintDetail:
    row: ComplaintRow
    raised_by: str | None
    timeline: Sequence[ComplaintEvent]
    photos: Mapping[uuid.UUID, Sequence[ComplaintPhoto]]
    names: Mapping[uuid.UUID, str]
    may: Sequence[Act]


@dataclass(frozen=True)
class ComplaintFilter:
    show: Show = "active"
    category: Category | None = None
    unit_id: uuid.UUID | None = None
    late: bool = False
    waiting: bool = False
    mine: bool = False
    search: str | None = None


def _for_office(uow: SocietyUnitOfWork, clock: Clock) -> ColumnElement[bool]:
    """All of them, or those of the buildings for which the person was appointed."""
    nodes = nodes_of(uow, clock, READ)
    return Complaint.node_id.in_(nodes) if nodes else true()


def _active() -> ColumnElement[bool]:
    return Complaint.status.in_(ACTIVE)


def _late(clock: Clock) -> ColumnElement[bool]:
    return and_(_active(), Complaint.due_at <= clock.now())


def list_complaints(
    uow: SocietyUnitOfWork,
    clock: Clock,
    chosen: ComplaintFilter,
    *,
    limit: int,
    cursor: str | None = None,
) -> Page[ComplaintRow]:
    """For the office. What still has to be done comes in the order in which it is due."""
    conditions = [_for_office(uow, clock)]
    if chosen.category is not None:
        conditions.append(Complaint.category == chosen.category)
    if chosen.unit_id is not None:
        conditions.append(Complaint.unit_id == chosen.unit_id)
    if chosen.late:
        conditions.append(_late(clock))
    if chosen.waiting:
        conditions.append(Complaint.status.in_(WAITING))
    if chosen.mine:
        conditions.append(Complaint.assignee_id == uow.context.actor.user_id)
    if chosen.search:
        conditions.append(_matches(chosen.search))
    return _page(uow, clock, chosen.show, conditions, limit, cursor)


def _matches(search: str) -> ColumnElement[bool]:
    """Words of the title, or the number as it is printed: "C-2027-0014", or only "14"."""
    parts = search.strip().removeprefix("C-").removeprefix("c-").split("-")
    in_title = Complaint.title.ilike(contains(search.strip()))
    # Longer numbers are not numbers of complaints, and would not fit the column.
    if len(parts) > 2 or not all(part.isascii() and part.isdigit() for part in parts):
        return in_title
    if any(len(part) > 9 for part in parts):
        return in_title
    number = Complaint.serial == int(parts[-1])
    if len(parts) == 2:
        number = and_(number, Complaint.year == int(parts[0]))
    return or_(in_title, number)


def list_my_complaints(
    uow: SocietyUnitOfWork, clock: Clock, *, limit: int, cursor: str | None = None
) -> Page[ComplaintRow]:
    """As a resident or an owner, the newest first."""
    uow.authorise(READ_OWN)
    return _page(uow, clock, None, [whose(uow, clock).condition()], limit, cursor)


def list_my_work(
    uow: SocietyUnitOfWork, clock: Clock, *, limit: int, cursor: str | None = None
) -> Page[ComplaintRow]:
    """What was given to this person and is not finished."""
    uow.authorise(READ_OWN)
    conditions = [Complaint.assignee_id == uow.context.actor.user_id]
    if not uow.may(WORK):
        # A role for some buildings, or none any more.
        conditions.append(Complaint.node_id.in_(my_nodes(uow, clock, WORK)))
    return _page(uow, clock, "active", conditions, limit, cursor)


def _page(
    uow: SocietyUnitOfWork,
    clock: Clock,
    show: Show | None,
    conditions: Sequence[ColumnElement[bool]],
    limit: int,
    cursor: str | None,
) -> Page[ComplaintRow]:
    query = select(Complaint).where(Complaint.society_id == uow.society_id, *conditions)
    if show == "active":
        query = query.where(_active()).order_by(Complaint.due_at, Complaint.id)
        if cursor is not None:
            query = query.where(tuple_(Complaint.due_at, Complaint.id) > _due_cursor(cursor))
    else:
        if show is not None:
            query = query.where(Complaint.status == show)
        query = query.order_by(Complaint.id.desc())
        if cursor is not None:
            query = query.where(Complaint.id < id_from_cursor(cursor))
    found = uow.session.scalars(query.limit(limit + 1)).all()
    rows, following = _rows(uow, clock, found[:limit]), None
    if len(found) > limit:
        last = found[limit - 1]
        following = (
            encode_key_cursor(last.due_at.isoformat(), last.id)
            if show == "active"
            else encode_cursor(last.id)
        )
    return Page(rows, following)


def _due_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    due, last = key_from_cursor(cursor)
    try:
        return datetime.fromisoformat(due), last
    except ValueError as error:
        raise Invalid(
            fields=[FieldError("query.cursor", "cursor_invalid", "Unknown cursor")]
        ) from error


def _rows(uow: SocietyUnitOfWork, clock: Clock, found: Sequence[Complaint]) -> list[ComplaintRow]:
    units = known_units(uow, {one.unit_id for one in found if one.unit_id})
    buildings = {node.id: node.name for node in present_nodes(uow)} if found else {}
    names = names_of(uow, {one.assignee_id for one in found})
    unread = unread_sources(uow, SOURCE) if found else set()
    now = clock.now()
    return [
        ComplaintRow(
            one,
            units[one.unit_id].label if one.unit_id else None,
            buildings.get(one.node_id) if one.node_id else None,
            names.get(one.assignee_id) if one.assignee_id else None,
            late=one.status in ACTIVE and one.due_at <= now,
            unread=one.id in unread,
        )
        for one in found
    ]


def seen_complaint(
    uow: SocietyUnitOfWork, clock: Clock, complaint_id: uuid.UUID, *, lock: bool = False
) -> tuple[Complaint, Viewer]:
    """One that this person may see. Any other does not exist for them."""
    complaint = get_row(uow, Complaint, complaint_id, lock=lock)
    viewer = viewer_of(uow, clock, complaint)
    if not viewer.sees:
        raise NotFound
    return complaint, viewer


def read_complaint(
    uow: SocietyUnitOfWork, clock: Clock, complaint_id: uuid.UUID
) -> ComplaintDetail:
    uow.authorise(READ_OWN)
    complaint, _ = seen_complaint(uow, clock, complaint_id)
    mark_source_read(uow, clock, SOURCE, complaint.id)
    return detail(uow, clock, complaint)


def detail(uow: SocietyUnitOfWork, clock: Clock, complaint: Complaint) -> ComplaintDetail:
    viewer = viewer_of(uow, clock, complaint)
    timeline = uow.session.scalars(_timeline(uow, complaint, viewer)).all()
    photos: dict[uuid.UUID, list[ComplaintPhoto]] = defaultdict(list)
    for photo in _photos(uow, [entry.id for entry in timeline]):
        photos[photo.event_id].append(photo)
    people = {complaint.created_by, *(who for one in timeline for who in _people(one))}
    names = names_of(uow, people)
    (row,) = _rows(uow, clock, [complaint])
    return ComplaintDetail(
        row,
        names.get(complaint.created_by) if complaint.created_by else None,
        timeline,
        photos,
        names,
        acts_of(uow, clock, complaint, viewer),
    )


def _people(entry: ComplaintEvent) -> tuple[uuid.UUID | None, uuid.UUID | None]:
    return entry.created_by, entry.assignee_id


def _timeline(
    uow: SocietyUnitOfWork, complaint: Complaint, viewer: Viewer
) -> Select[ComplaintEvent]:
    query = select(ComplaintEvent).where(
        ComplaintEvent.society_id == uow.society_id, ComplaintEvent.complaint_id == complaint.id
    )
    if not viewer.inside:
        query = query.where(ComplaintEvent.internal.is_(False))
    return query.order_by(ComplaintEvent.id)


def _photos(uow: SocietyUnitOfWork, entries: Collection[uuid.UUID]) -> Sequence[ComplaintPhoto]:
    return uow.session.scalars(
        select(ComplaintPhoto)
        .where(ComplaintPhoto.society_id == uow.society_id, ComplaintPhoto.event_id.in_(entries))
        .order_by(ComplaintPhoto.id)
    ).all()


def photos_to_open(
    uow: SocietyUnitOfWork, clock: Clock, complaint_id: uuid.UUID
) -> list[tuple[uuid.UUID, StoredFile]]:
    """Each photo that this person may see, with its file."""
    uow.authorise(READ_OWN)
    complaint, viewer = seen_complaint(uow, clock, complaint_id)
    entries = [entry.id for entry in uow.session.scalars(_timeline(uow, complaint, viewer))]
    photos = _photos(uow, entries)
    files = known_files(uow, {photo.file_id for photo in photos})
    return [(photo.id, files[photo.file_id]) for photo in photos]


@dataclass(frozen=True)
class Summary:
    active: int = 0
    waiting: int = 0
    late: int = 0
    on_hold: int = 0
    # Put right, and the resident has not said yet whether it is.
    to_confirm: int = 0
    mine: int = 0
    by_category: Mapping[Category, int] = field(default_factory=dict)


def summarise(uow: SocietyUnitOfWork, clock: Clock) -> Summary:
    """How many there are now, for the office."""
    allowed = and_(Complaint.society_id == uow.society_id, _for_office(uow, clock))
    me = uow.context.actor.user_id
    counts = uow.session.execute(
        select(
            func.count().filter(_active()),
            func.count().filter(Complaint.status.in_(WAITING)),
            func.count().filter(_late(clock)),
            func.count().filter(Complaint.status == Status.ON_HOLD),
            func.count().filter(Complaint.status == Status.RESOLVED),
            func.count().filter(_active(), Complaint.assignee_id == me),
        ).where(allowed, Complaint.status != Status.CLOSED)
    ).one()
    kinds = uow.session.execute(
        select(Complaint.category, func.count())
        .where(allowed, _active())
        .group_by(Complaint.category)
    )
    return Summary(*counts, {Category(category): count for category, count in kinds})


@dataclass(frozen=True)
class Candidate:
    user_id: uuid.UUID
    name: str


def list_candidates(
    uow: SocietyUnitOfWork, clock: Clock, node_id: uuid.UUID | None
) -> list[Candidate]:
    """Who can be given a complaint about this building, or about the whole society."""
    uow.authorise(MANAGE, Scope("node", node_id) if node_id else None)
    names = names_of(uow, holders(uow, clock, WORK, node_id))
    found = [Candidate(user_id, name) for user_id, name in names.items()]
    return sorted(found, key=lambda one: (one.name.lower(), one.user_id))
