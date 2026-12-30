"""Puts invented complaints into one local society, as its people would."""

import struct
import uuid
import zlib
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.clock import Clock
from app.core.context import Actor, SocietyContext
from app.core.database import Database, SocietyUnitOfWork
from app.entrypoints.composition import build_access
from app.modules.complaints.application import steps
from app.modules.complaints.application.raising import (
    NewComplaint,
    raise_complaint,
    record_complaint,
)
from app.modules.complaints.application.reading import ComplaintDetail
from app.modules.complaints.domain.complaints import Category, Place, Priority
from app.modules.complaints.infrastructure.tables import Complaint
from app.modules.documents.application.files import (
    NewFile,
    examine,
    incoming_key,
    record_verdict,
    start_upload,
)
from app.modules.society.infrastructure.tables import Unit
from app.shared.dates import india_date
from devtools.local_files import LocalFiles

NORMAL, URGENT = Priority.NORMAL, Priority.URGENT


class _Then:
    """A clock that stands at some hours ago."""

    def __init__(self, now: datetime) -> None:
        self._now, self.hours = now, 0.0

    def now(self) -> datetime:
        return (self._now - timedelta(hours=self.hours)).astimezone(UTC)


def keep_example_complaints(
    society_side: Database,
    clock: Clock,
    files: LocalFiles,
    society_id: uuid.UUID,
    people: dict[str, uuid.UUID],
) -> None:
    """Does nothing if there are complaints already. `people` are the `office`, a `resident` and
    the `staff`."""
    then, storage = _Then(clock.now()), files.storage()
    # Whether somebody may do it depends on today, since they joined just now.
    access = build_access(clock)

    def act(who: str) -> SocietyContext:
        return SocietyContext(society_id, Actor(people[who]), "local-seed")

    def step(
        who: str, hours: float, what: Callable[..., ComplaintDetail], *args: object
    ) -> uuid.UUID:
        """Does one thing as this person, so many hours ago."""
        then.hours = hours
        with society_side.society_transaction(act(who), access) as uow:
            return what(uow, then, *args).row.complaint.id

    def photo(uow: SocietyUnitOfWork, name: str, stain: tuple[int, int, int]) -> uuid.UUID:
        content = _picture(stain)
        file, _ = start_upload(uow, then, storage, NewFile(name, "image/png", len(content)))
        uow.session.flush()
        files.write(incoming_key(society_id, file.id), content, file.content_type)
        record_verdict(uow, then, file.id, examine(storage, file))
        uow.session.flush()
        files.delete(incoming_key(society_id, file.id))
        return file.id

    with society_side.society_transaction(act("office"), access) as uow:
        if uow.session.scalar(select(Complaint.id).limit(1)):
            return
        flat = uow.session.scalar(select(Unit.id).where(Unit.label == "A-101"))
        building = uow.session.scalar(select(Unit.node_id).where(Unit.label == "A-101"))
    if flat is None:
        return
    staff, today = people["staff"], india_date(clock.now())
    around = Place.BUILDING if building else Place.SOCIETY

    def mine(
        title: str, details: str | None, kind: Category, place: Place, where: str
    ) -> Callable[..., ComplaintDetail]:
        def add(
            uow: SocietyUnitOfWork, clock: Clock, *stain: tuple[int, int, int]
        ) -> ComplaintDetail:
            photos = [photo(uow, "photo.png", one) for one in stain]
            new = NewComplaint(title, details, kind, NORMAL, place, where, flat, photos=photos)
            return raise_complaint(uow, clock, new)

        return add

    def seen(title: str, kind: Category, priority: Priority, where: str) -> NewComplaint:
        return NewComplaint(title, None, kind, priority, Place.SOCIETY, where, None)

    lift = mine("The lift stops between floors", None, Category.LIFT, around, "Second floor")
    one = step("resident", 480, lift)
    step("office", 478, steps.assign_complaint, one, staff, "Mechanic of the lift company", None)
    step("staff", 470, steps.start_work, one, None)
    step("staff", 465, steps.resolve_complaint, one, "The door sensor was replaced.", [])
    step("resident", 450, steps.confirm_complaint, one, 4, "Runs well again. Thank you.")

    damp = mine(
        "Damp patch on the bedroom ceiling",
        "It has grown since the last rain.",
        Category.BUILDING,
        Place.HOME,
        "Bedroom",
    )
    one = step("resident", 74, damp, (176, 158, 120))
    step("office", 70, steps.assign_complaint, one, staff, None, "Please look at the terrace too")
    step("staff", 50, steps.start_work, one, "I will come tomorrow at ten.")
    reason = "The terrace has to dry before it can be sealed."
    step("staff", 27, steps.put_on_hold, one, reason, today + timedelta(days=5))

    lamp = seen("The lamp at the main gate is broken", Category.ELECTRICAL, NORMAL, "Main gate")
    one = step("office", 52, record_complaint, lamp)
    step("office", 52, steps.assign_complaint, one, staff, None, None)

    landing = mine("No light on the landing", None, Category.ELECTRICAL, around, "Third floor")
    one = step("resident", 26, landing)
    step("office", 25, steps.assign_complaint, one, staff, None, None)
    step("staff", 3, steps.resolve_complaint, one, "New lamp and a new switch.", [])

    bins = seen("Rubbish lies beside the bins", Category.CLEANING, URGENT, "Behind Tower A")
    step("office", 6, record_complaint, bins)

    tap = mine(
        "The kitchen tap drips",
        "About a glass in an hour. Somebody is at home after five.",
        Category.PLUMBING,
        Place.HOME,
        "Kitchen",
    )
    step("resident", 4, tap, (120, 140, 150))


def _picture(stain: tuple[int, int, int], width: int = 480, height: int = 360) -> bytes:
    """A pale wall with a stain on it, in the place of a photo."""
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            far = ((x - width * 0.55) / 150) ** 2 + ((y - height * 0.45) / 95) ** 2
            part = max(0.0, 1 - far) * 0.8
            shade = 232 - y // 12 - (x * 7 + y * 13) % 5
            rows.extend(int(shade * (1 - part) + colour * part) for colour in stain)

    def chunk(kind: bytes, body: bytes) -> bytes:
        check = zlib.crc32(kind + body)
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", check)

    head = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", head)
        + chunk(b"IDAT", zlib.compress(bytes(rows)))
        + chunk(b"IEND", b"")
    )
