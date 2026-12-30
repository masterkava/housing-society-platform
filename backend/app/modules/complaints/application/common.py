"""What every step with a complaint needs: who is asking, the timeline, the time limit, messages."""

import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import ColumnElement, and_, false, or_, select

from app.core.access import Scope
from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid
from app.core.events import EventPayload, SocietyEvent, publish
from app.core.records import touch
from app.modules.access.public import RoleKey, appointed_users, my_nodes, present_users, roles_with
from app.modules.audit.public import record_audit
from app.modules.committee.public import office_holders
from app.modules.complaints.domain.complaints import (
    ACTIVE,
    PHOTOS,
    POSSIBLE,
    REOPEN_WITHIN,
    USUAL,
    Act,
    Category,
    Entry,
    Hours,
    Place,
    Priority,
    Status,
    reference,
)
from app.modules.complaints.infrastructure.tables import (
    CategoryRule,
    Complaint,
    ComplaintEvent,
    ComplaintPhoto,
)
from app.modules.documents.public import use_file
from app.modules.notifications.public import NewMessage, tell_members
from app.modules.people.public import accounts_of_parties
from app.modules.property.public import (
    current_ownership,
    my_occupancies,
    my_tenures,
    residents_of,
)
from app.modules.society.public import known_units, present_nodes
from app.shared.identifiers import new_id

READ = "complaints.complaint.read"
MANAGE = "complaints.complaint.manage"
WORK = "complaints.complaint.work"
RAISE = "complaints.home.create"
READ_OWN = "complaints.own.read"
UPDATE_OWN = "complaints.own.update"
MANAGE_RULES = "complaints.rule.manage"

# What a message about a complaint refers to, and what the apps open.
SOURCE = "complaints.complaint"


class NotNow(Conflict):
    code = "complaints.not_now"
    title = "The complaint has moved on"


class NobodyAssigned(Conflict):
    code = "complaints.nobody_assigned"
    title = "Give the complaint to somebody first"


class TooLate(Conflict):
    code = "complaints.too_late"
    title = "The time for opening it again has passed. Raise a new complaint"


class DeadlinePassed(EventPayload):
    complaint_id: uuid.UUID
    due_at: datetime


class ConfirmationLapsed(EventPayload):
    complaint_id: uuid.UUID
    resolved_at: datetime


# Both are held back until that moment. They do nothing if the complaint has moved on by then.
DEADLINE_PASSED = SocietyEvent("complaints.deadline_passed.v1", DeadlinePassed)
CONFIRMATION_LAPSED = SocietyEvent("complaints.confirmation_lapsed.v1", ConfirmationLapsed)


# Who is asking


@dataclass(frozen=True)
class Mine:
    """The homes and flats for which the person may raise complaints today."""

    user_id: uuid.UUID | None
    homes: Collection[uuid.UUID]
    tenures: Collection[uuid.UUID]

    def condition(self) -> ColumnElement[bool]:
        """Own complaints, those of the home, and those about a flat that its owners may see. A
        complaint about the stairs stays between whoever raised it and the office."""
        return or_(
            and_(Complaint.created_by == self.user_id, Complaint.by_office.is_(False)),
            and_(
                Complaint.occupancy_id.in_(self.homes) if self.homes else false(),
                or_(Complaint.place == Place.HOME, Complaint.by_office),
            ),
            and_(
                Complaint.tenure_id.in_(self.tenures) if self.tenures else false(),
                or_(Complaint.place == Place.HOME, Complaint.by_office),
            ),
        )


def whose(uow: SocietyUnitOfWork, clock: Clock) -> Mine:
    return Mine(
        uow.context.actor.user_id,
        my_occupancies(uow, clock, RAISE),
        my_tenures(uow, clock, RAISE),
    )


def nodes_of(uow: SocietyUnitOfWork, clock: Clock, permission: str) -> set[uuid.UUID]:
    """The buildings to which the person is limited, and nothing for the whole society. Refuses
    whoever has no such role at all, before anything is looked up."""
    nodes = set() if uow.may(permission) else set(my_nodes(uow, clock, permission))
    uow.authorise(permission, Scope("node", min(nodes)) if nodes else None)
    return nodes


def target_of(complaint: Complaint) -> Scope | None:
    """The building, for people who are appointed for one. None means the whole society."""
    return Scope("node", complaint.node_id) if complaint.node_id else None


@dataclass(frozen=True)
class Viewer:
    # Of the office, or of the committee.
    reads: bool
    manages: bool
    # It was given to them, and they still have such a role.
    works: bool
    raised: bool
    # They may act for the home or the flat it belongs to.
    concerned: bool
    # It is about a flat of theirs in which others live.
    looks_on: bool

    @property
    def sees(self) -> bool:
        return self.inside or self.raised or self.concerned or self.looks_on

    @property
    def inside(self) -> bool:
        """Reads what the office writes for itself."""
        return self.reads or self.manages or self.works


def viewer_of(uow: SocietyUnitOfWork, clock: Clock, complaint: Complaint) -> Viewer:
    target, mine = target_of(complaint), whose(uow, clock)
    raised = complaint.created_by == mine.user_id and not complaint.by_office
    together = complaint.place == Place.HOME or complaint.by_office
    lives = complaint.occupancy_id in mine.homes and (raised or together)
    owns = complaint.tenure_id in mine.tenures and (raised or together)
    return Viewer(
        reads=uow.may(READ, target),
        manages=uow.may(MANAGE, target),
        works=complaint.assignee_id == mine.user_id and uow.may(WORK, target),
        raised=raised,
        concerned=lives or (owns and complaint.occupancy_id is None),
        looks_on=owns and complaint.occupancy_id is not None,
    )


def acts_of(
    uow: SocietyUnitOfWork, clock: Clock, complaint: Complaint, viewer: Viewer
) -> list[Act]:
    """What this person may do now. The steps check the same."""
    works = viewer.manages or viewer.works
    allowed = {
        Act.COMMENT: works or viewer.concerned,
        Act.NOTE: works,
        Act.CHANGE: viewer.manages,
        Act.ASSIGN: viewer.manages,
        Act.START: works and complaint.assignee_id is not None,
        Act.HOLD: works,
        Act.RESOLVE: works,
        Act.CLOSE: viewer.manages,
        Act.CONFIRM: viewer.concerned and _to_confirm(complaint),
        Act.REOPEN: (viewer.concerned or viewer.manages) and may_reopen(clock, complaint),
        Act.WITHDRAW: viewer.concerned,
        Act.SHARE: viewer.raised and viewer.concerned and _to_share(uow, clock, complaint),
    }
    return [act for act in Act if allowed[act] and complaint.status in POSSIBLE[act]]


def _to_confirm(complaint: Complaint) -> bool:
    return complaint.rating is None and complaint.outcome in (None, "done")


def may_reopen(clock: Clock, complaint: Complaint) -> bool:
    ended = complaint.resolved_at or complaint.closed_at
    return ended is not None and clock.now() < ended + REOPEN_WITHIN


def _to_share(uow: SocietyUnitOfWork, clock: Clock, complaint: Complaint) -> bool:
    """Only what is about the flat, and only if its owner is somebody else."""
    if complaint.place != Place.HOME or complaint.tenure_id or not complaint.unit_id:
        return False
    ownership = current_ownership(uow, clock, complaint.unit_id)
    return ownership is not None and ownership.tenure_id not in my_tenures(uow, clock, RAISE)


# The timeline


def write(
    uow: SocietyUnitOfWork,
    clock: Clock,
    complaint: Complaint,
    kind: Entry,
    *,
    note: str | None = None,
    internal: bool = False,
    until: date | None = None,
    rating: int | None = None,
    photos: Sequence[uuid.UUID] = (),
    by_itself: bool = False,
) -> None:
    """One line of the timeline, and the audit record of a step that somebody took."""
    given = kind is Entry.ASSIGNED
    entry = ComplaintEvent(
        id=new_id(),
        society_id=uow.society_id,
        complaint_id=complaint.id,
        kind=kind,
        note=note,
        internal=internal,
        assignee_id=complaint.assignee_id if given else None,
        helper=complaint.helper if given else None,
        until=until,
        rating=rating,
        created_at=clock.now(),
        created_by=None if by_itself else uow.context.actor.user_id,
    )
    uow.session.add(entry)
    uow.session.flush()
    _attach(uow, entry, photos)
    if by_itself:
        complaint.version += 1
        complaint.updated_at, complaint.updated_by = clock.now(), None
    else:
        if kind is not Entry.RAISED:
            touch(uow, clock, complaint, complaint.version)
        # What people wrote stays in the timeline.
        record_audit(
            uow,
            clock,
            action=f"complaints.complaint.{kind}",
            object_type=SOURCE,
            object_id=complaint.id,
        )
    uow.session.flush()


def _attach(uow: SocietyUnitOfWork, entry: ComplaintEvent, photos: Sequence[uuid.UUID]) -> None:
    if len(set(photos)) != len(photos) or len(photos) > PHOTOS:
        raise Invalid(fields=[FieldError("body.photos", "too_many_photos", "Fewer photos")])
    for file_id in photos:
        file = use_file(uow, file_id, "complaints.photo")
        if not file.content_type.startswith("image/"):
            raise Invalid(fields=[FieldError("body.photos", "not_a_photo", "Only photos")])
        uow.session.add(
            ComplaintPhoto(
                id=new_id(), society_id=uow.society_id, event_id=entry.id, file_id=file.id
            )
        )
    uow.session.flush()


# The time limit


def hours_of(uow: SocietyUnitOfWork, category: Category) -> tuple[Hours, uuid.UUID | None]:
    """What the society decided, and who gets such complaints."""
    rule = uow.session.scalar(
        select(CategoryRule).where(
            CategoryRule.society_id == uow.society_id, CategoryRule.category == category
        )
    )
    if rule is None:
        return USUAL[category], None
    return Hours(rule.normal_hours, rule.urgent_hours), rule.assignee_id


def allowed_time(uow: SocietyUnitOfWork, category: str, priority: str) -> timedelta:
    hours, _ = hours_of(uow, Category(category))
    return hours.of(Priority(priority))


def watch(uow: SocietyUnitOfWork, clock: Clock, complaint: Complaint) -> None:
    """The committee is told when this time passes and nothing was put right."""
    if complaint.escalated_at is None:
        publish(
            uow,
            DEADLINE_PASSED,
            DeadlinePassed(complaint_id=complaint.id, due_at=complaint.due_at),
            clock,
            not_before=complaint.due_at,
        )


# Telling people


def managers(uow: SocietyUnitOfWork, clock: Clock, complaint: Complaint) -> set[uuid.UUID]:
    return holders(uow, clock, MANAGE, complaint.node_id)


def holders(
    uow: SocietyUnitOfWork, clock: Clock, permission: str, node_id: uuid.UUID | None
) -> set[uuid.UUID]:
    return appointed_users(uow, clock, permission, node_id) | office_holders(
        uow, clock, roles_with(permission)
    )


def overseers(uow: SocietyUnitOfWork, clock: Clock, complaint: Complaint) -> set[uuid.UUID]:
    """Who hears that a complaint is late."""
    return managers(uow, clock, complaint) | office_holders(uow, clock, [RoleKey.CHAIRMAN])


def residents(uow: SocietyUnitOfWork, clock: Clock, complaint: Complaint) -> set[uuid.UUID]:
    """Whoever raised it, or the household for which the office wrote it down."""
    if not complaint.by_office:
        return present_users(uow, [complaint.created_by] if complaint.created_by else [])
    if complaint.occupancy_id:
        return accounts_of_parties(uow, residents_of(uow, clock, complaint.occupancy_id))
    if complaint.tenure_id and complaint.unit_id:
        ownership = current_ownership(uow, clock, complaint.unit_id)
        if ownership and ownership.tenure_id == complaint.tenure_id:
            return accounts_of_parties(uow, ownership.owners)
    return set()


def assignee(uow: SocietyUnitOfWork, clock: Clock, complaint: Complaint) -> set[uuid.UUID]:
    """If they still have such a role."""
    candidates = holders(uow, clock, WORK, complaint.node_id)
    return {complaint.assignee_id} & candidates if complaint.assignee_id else set()


def tell(
    uow: SocietyUnitOfWork,
    clock: Clock,
    complaint: Complaint,
    what: str,
    people: Collection[uuid.UUID],
    values: Mapping[str, str] | None = None,
) -> None:
    """Nobody is told what they did themselves."""
    tell_members(
        uow,
        clock,
        NewMessage(
            f"complaints.{what}",
            {
                "reference": reference(complaint.year, complaint.serial),
                "title": complaint.title,
                "where": where(uow, complaint),
                **(values or {}),
            },
            SOURCE,
            complaint.id,
            urgent=complaint.priority == Priority.URGENT and complaint.status in ACTIVE,
        ),
        set(people) - ({uow.context.actor.user_id} if what != "escalated" else set()),
    )


def where(uow: SocietyUnitOfWork, complaint: Complaint) -> str:
    if complaint.place == Place.HOME and complaint.unit_id:
        spot = known_units(uow, [complaint.unit_id])[complaint.unit_id].label
    elif complaint.place == Place.BUILDING:
        names = {node.id: node.name for node in present_nodes(uow)}
        spot = (names.get(complaint.node_id) if complaint.node_id else None) or "The building"
    else:
        spot = "The society"
    return ", ".join(part for part in (spot, complaint.location) if part)


def require(act: Act, complaint: Complaint) -> None:
    if Status(complaint.status) not in POSSIBLE[act]:
        raise NotNow
