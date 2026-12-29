"""Parking places, and which flat each is allotted to."""

import uuid
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError
from app.core.records import created, dated, end_row, get_row, not_over, touch
from app.modules.property.application.common import READ_REGISTER, audit
from app.modules.property.domain.register import SlotKind
from app.modules.property.infrastructure.tables import ParkingAllotment, ParkingSlot
from app.modules.society.public import current_unit, require_node
from app.shared.dates import india_date
from app.shared.labels import sort_key

MANAGE_PARKING = "property.parking.manage"


class SlotTaken(Conflict):
    code = "property.slot_taken"
    title = "This place is allotted to a flat. End that first"


class SlotFree(Conflict):
    code = "property.slot_free"
    title = "This place is not allotted"


class SlotKnown(Conflict):
    code = "property.slot_known"
    title = "Some of these places exist already"


class SlotRemoved(Conflict):
    code = "property.slot_removed"
    title = "This place was removed"


@dataclass(frozen=True)
class NewSlot:
    label: str
    kind: SlotKind = SlotKind.COVERED
    node_id: uuid.UUID | None = None


def list_slots(
    uow: SocietyUnitOfWork, clock: Clock
) -> list[tuple[ParkingSlot, ParkingAllotment | None]]:
    """All of them at once, each with its present allotment."""
    uow.authorise(READ_REGISTER)
    rows = uow.session.execute(
        select(ParkingSlot, ParkingAllotment)
        .outerjoin(
            ParkingAllotment,
            not_over(ParkingAllotment, uow.society_id, india_date(clock.now()))
            & (ParkingAllotment.slot_id == ParkingSlot.id),
        )
        .where(ParkingSlot.society_id == uow.society_id, ParkingSlot.removed_at.is_(None))
        .order_by(ParkingSlot.sort_key)
    )
    return [(row[0], row[1]) for row in rows]


def add_slots(uow: SocietyUnitOfWork, clock: Clock, new: Sequence[NewSlot]) -> list[ParkingSlot]:
    uow.authorise(MANAGE_PARKING)
    uow.lock("parking")
    for node_id in {slot.node_id for slot in new if slot.node_id}:
        require_node(uow, node_id)
    keys = [sort_key(slot.label) for slot in new]
    taken = set(
        uow.session.scalars(
            select(ParkingSlot.sort_key).where(
                ParkingSlot.society_id == uow.society_id,
                ParkingSlot.removed_at.is_(None),
                ParkingSlot.sort_key.in_(keys),
            )
        )
    ) | {key for key, times in Counter(keys).items() if times > 1}
    if taken:
        raise SlotKnown(
            fields=[
                FieldError(f"body.items.{position}.label", "label_taken", "Already in use")
                for position, key in enumerate(keys)
                if key in taken
            ]
        )
    rows = [
        ParkingSlot(
            **created(uow, clock),
            label=slot.label,
            sort_key=key,
            kind=slot.kind,
            node_id=slot.node_id,
        )
        for slot, key in zip(new, keys, strict=True)
    ]
    uow.session.add_all(rows)
    uow.session.flush()
    return rows


def _slot(uow: SocietyUnitOfWork, slot_id: uuid.UUID) -> ParkingSlot:
    slot = get_row(uow, ParkingSlot, slot_id, lock=True)
    if slot.removed_at is not None:
        raise SlotRemoved
    return slot


def _allotment(uow: SocietyUnitOfWork, clock: Clock, slot: ParkingSlot) -> ParkingAllotment | None:
    return uow.session.scalar(
        select(ParkingAllotment)
        .where(
            not_over(ParkingAllotment, uow.society_id, india_date(clock.now())),
            ParkingAllotment.slot_id == slot.id,
        )
        .limit(1)
    )


def allot_slot(
    uow: SocietyUnitOfWork, clock: Clock, slot_id: uuid.UUID, unit_id: uuid.UUID, since: date
) -> tuple[ParkingSlot, ParkingAllotment]:
    uow.authorise(MANAGE_PARKING)
    slot = _slot(uow, slot_id)
    current_unit(uow, unit_id)
    values = dated(uow, clock, since)
    if uow.session.scalar(
        select(ParkingAllotment.id)
        .where(
            ParkingAllotment.society_id == uow.society_id,
            ParkingAllotment.slot_id == slot.id,
            ParkingAllotment.superseded_at.is_(None),
            ParkingAllotment.period.overlaps(values["period"]),
        )
        .limit(1)
    ):
        raise SlotTaken
    row = ParkingAllotment(**values, slot_id=slot.id, unit_id=unit_id)
    uow.session.add(row)
    uow.session.flush()
    audit(uow, clock, "parking.allotted", unit_id, {"slot": slot.label, "since": str(since)})
    return slot, row


def release_slot(
    uow: SocietyUnitOfWork, clock: Clock, slot_id: uuid.UUID, day: date, reason: str
) -> tuple[ParkingSlot, ParkingAllotment]:
    uow.authorise(MANAGE_PARKING)
    slot = _slot(uow, slot_id)
    row = _allotment(uow, clock, slot)
    if row is None:
        raise SlotFree
    end_row(clock, row, day)
    audit(uow, clock, "parking.released", row.unit_id, {"slot": slot.label}, reason)
    return slot, row


def remove_slot(uow: SocietyUnitOfWork, clock: Clock, slot_id: uuid.UUID) -> None:
    uow.authorise(MANAGE_PARKING)
    slot = _slot(uow, slot_id)
    if _allotment(uow, clock, slot) is not None:
        raise SlotTaken
    touch(uow, clock, slot, slot.version)
    slot.removed_at = clock.now()
