"""A new complaint, from a resident or written down by the office."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, select

from app.core.access import Scope
from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import FieldError, Invalid, NotFound, TooManyRequests
from app.core.records import created
from app.modules.complaints.application.common import (
    MANAGE,
    RAISE,
    UPDATE_OWN,
    WORK,
    assignee,
    holders,
    hours_of,
    managers,
    residents,
    tell,
    watch,
    write,
)
from app.modules.complaints.application.reading import ComplaintDetail, detail
from app.modules.complaints.domain.complaints import Category, Entry, Place, Priority, Status
from app.modules.complaints.infrastructure.tables import Complaint
from app.modules.property.public import (
    Stake,
    current_occupancy,
    current_ownership,
    my_stake_in,
)
from app.modules.society.public import current_unit, require_node
from app.shared.dates import india_date

# Of one person in a day. Nobody has that much to complain about.
EACH_DAY = 20


@dataclass(frozen=True)
class NewComplaint:
    title: str
    details: str | None
    category: Category
    priority: Priority
    place: Place
    location: str | None
    unit_id: uuid.UUID | None
    node_id: uuid.UUID | None = None
    photos: Sequence[uuid.UUID] = ()


def raise_complaint(uow: SocietyUnitOfWork, clock: Clock, new: NewComplaint) -> ComplaintDetail:
    """By somebody who lives in the flat or owns it."""
    uow.authorise(UPDATE_OWN)
    stake = my_stake_in(uow, clock, RAISE, new.unit_id) if new.unit_id else None
    if new.unit_id is None or stake is None:
        # Whether it is another flat or none at all is not theirs to know.
        raise NotFound
    home = stake.occupancy_id
    uow.authorise(RAISE, Scope("occupancy", home) if home else Scope("unit", new.unit_id))
    _not_too_many(uow, clock)
    return _add(uow, clock, new, stake, by_office=False)


def record_complaint(uow: SocietyUnitOfWork, clock: Clock, new: NewComplaint) -> ComplaintDetail:
    """By the office, for somebody who called or came by, or because it saw something itself."""
    uow.authorise(MANAGE, office_target(new))
    if new.place is Place.HOME and new.unit_id is None:
        raise Invalid(fields=[FieldError("body.unit_id", "flat_needed", "Choose the flat")])
    stake = Stake()
    if new.unit_id is not None:
        occupancy_id = current_occupancy(uow, clock, new.unit_id)
        ownership = None if occupancy_id else current_ownership(uow, clock, new.unit_id)
        stake = Stake(occupancy_id, ownership.tenure_id if ownership else None)
    return _add(uow, clock, new, stake, by_office=True)


def office_target(new: NewComplaint) -> Scope | None:
    if new.place is Place.SOCIETY:
        return None
    if new.unit_id is not None:
        return Scope("unit", new.unit_id)
    return Scope("node", new.node_id) if new.node_id else None


def _not_too_many(uow: SocietyUnitOfWork, clock: Clock) -> None:
    person = uow.context.actor.user_id
    uow.lock(f"complaints:{person}")
    today = uow.session.scalar(
        select(func.count())
        .select_from(Complaint)
        .where(
            Complaint.society_id == uow.society_id,
            Complaint.created_by == person,
            Complaint.created_at > clock.now() - timedelta(days=1),
        )
    )
    if (today or 0) >= EACH_DAY:
        raise TooManyRequests(3600)


def _node_of(uow: SocietyUnitOfWork, new: NewComplaint) -> uuid.UUID | None:
    """The building, so that whoever is appointed for it sees the complaint."""
    unit = current_unit(uow, new.unit_id) if new.unit_id else None
    if new.place is Place.SOCIETY:
        return None
    if unit is not None:
        node_id = unit.node_id
    else:
        node_id = require_node(uow, new.node_id).id if new.node_id else None
    if node_id is None and new.place is Place.BUILDING:
        raise Invalid(fields=[FieldError("body.place", "no_building", "Choose the society")])
    return node_id


def _add(
    uow: SocietyUnitOfWork, clock: Clock, new: NewComplaint, stake: Stake, *, by_office: bool
) -> ComplaintDetail:
    now, node_id = clock.now(), _node_of(uow, new)
    hours, usual = hours_of(uow, new.category)
    year = india_date(now).year
    # The number comes last among the locks, because every complaint of the society waits for it.
    uow.lock("complaints.serial")
    last = uow.session.scalar(
        select(func.max(Complaint.serial)).where(
            Complaint.society_id == uow.society_id, Complaint.year == year
        )
    )
    complaint = Complaint(
        **created(uow, clock),
        year=year,
        serial=(last or 0) + 1,
        title=new.title,
        details=new.details,
        category=new.category,
        priority=new.priority,
        place=new.place,
        location=new.location,
        unit_id=new.unit_id,
        node_id=node_id,
        occupancy_id=stake.occupancy_id,
        tenure_id=stake.tenure_id,
        by_office=by_office,
        status=Status.OPEN,
        counted_from=now,
        due_at=now + hours.of(new.priority),
    )
    uow.session.add(complaint)
    uow.session.flush()
    write(uow, clock, complaint, Entry.RAISED, photos=new.photos)
    watch(uow, clock, complaint)
    if by_office:
        tell(uow, clock, complaint, "recorded", residents(uow, clock, complaint))
    if usual in holders(uow, clock, WORK, node_id):
        complaint.assignee_id, complaint.status = usual, Status.ASSIGNED
        write(uow, clock, complaint, Entry.ASSIGNED, by_itself=True)
        tell(uow, clock, complaint, "given", assignee(uow, clock, complaint))
    else:
        tell(uow, clock, complaint, "raised", managers(uow, clock, complaint))
    return detail(uow, clock, complaint)
