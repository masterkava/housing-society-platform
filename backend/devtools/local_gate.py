"""Puts an invented gate into one local society: visitors, a parcel, an expected guest, daily help,
what a guard reported, and visitors of long ago that may be deleted one day."""

import uuid
from datetime import datetime, time, timedelta

from sqlalchemy import select

from app.core.clock import Clock
from app.core.context import Actor, SocietyContext
from app.core.database import Database, SocietyUnitOfWork
from app.core.records import created
from app.entrypoints.composition import build_access
from app.modules.people.infrastructure.tables import Party
from app.modules.property.application.occupancy import NewOccupancy
from app.modules.property.domain.register import OccupancyKind
from app.modules.property.public import insert_occupancy
from app.modules.society.infrastructure.tables import Unit
from app.modules.visitors.infrastructure.helper_tables import Helper, HelperFlat, HelperStay
from app.modules.visitors.infrastructure.tables import Gate, GateEntry, Incident, Pass
from app.shared.dates import INDIA, india_date

FLAT = "A-101"


def keep_example_gate(
    database: Database,
    clock: Clock,
    society_id: uuid.UUID,
    *,
    guard: uuid.UUID,
    resident: str,
) -> None:
    """`resident` owns the flat and moves in. Does nothing if there are gates already."""
    context = SocietyContext(society_id, Actor(guard, uuid.uuid7()), "local-seed")
    with database.society_transaction(context, build_access(clock)) as uow:
        uow.authorise("visitors.entry.record")
        if uow.session.scalar(select(Gate.id).where(Gate.society_id == society_id).limit(1)):
            return
        unit = uow.session.scalar(
            select(Unit.id).where(Unit.society_id == society_id, Unit.label == FLAT)
        )
        party = uow.session.scalar(
            select(Party.id).where(
                Party.society_id == society_id,
                Party.display_name == resident,
                Party.membership_id.is_not(None),
            )
        )
        if unit is None or party is None:
            return
        now = clock.now()
        home = insert_occupancy(
            uow, clock, unit, NewOccupancy(OccupancyKind.OWNER, party, since=india_date(now))
        )
        main, back = (
            Gate(**created(uow, clock), name=name, sort_key=name.lower())
            for name in ("Main gate", "Back gate")
        )
        uow.session.add_all([main, back])
        uow.session.flush()

        def came(hours: float, **values: object) -> GateEntry:
            when = now - timedelta(hours=hours)
            return GateEntry(
                **{
                    **created(uow, clock),
                    "created_at": when,
                    "gate_id": main.id,
                    "unit_id": unit,
                    "occupancy_id": home.id,
                    "people_count": 1,
                    **values,
                }
            )

        def ago(hours: float) -> object:
            return now - timedelta(hours=hours)

        uow.session.add_all(
            came(24 * days, kind="guest", visitor_name="Example Visitor", status="left",
                 basis="resident", entered_at=ago(24 * days), ended_at=ago(24 * days - 2),
                 updated_at=ago(24 * days - 2))
            for days in range(370, 440, 2)
        )  # fmt: skip
        uow.session.add_all(
            [
                came(26, kind="guest", visitor_name="Nikhil Rao", status="left", basis="resident",
                     answered_by=None, entered_at=ago(25.9), ended_at=ago(23)),
                came(9, kind="service", visitor_name="Salim", company="Cool Air Repairs",
                     status="left", basis="called", reason="Farah said yes on the intercom",
                     entered_at=ago(8.9), ended_at=ago(7.5)),
                came(5, kind="service", visitor_name="Raju", company="Lift maintenance",
                     unit_id=None, occupancy_id=None, status="inside", basis="society",
                     entered_at=ago(5), gate_id=back.id),
                came(2, kind="delivery", company="Quick Grocer", status="at_gate", basis="choice"),
                Pass(**created(uow, clock), unit_id=unit, occupancy_id=home.id, kind="guest",
                     visitor_name="Meera Joshi", people_count=3, admitted=0,
                     valid_from=now - timedelta(minutes=5), valid_until=now + timedelta(hours=20),
                     code="482913", status="issued"),
                Incident(**created(uow, clock), gate_id=back.id, kind="damage",
                         description="The barrier arm is bent and does not close"),
            ]
        )  # fmt: skip
        _keep_example_help(uow, clock, unit, home.id, main.id)


def _keep_example_help(
    uow: SocietyUnitOfWork, clock: Clock, unit: uuid.UUID, home: uuid.UUID, gate: uuid.UUID
) -> None:
    """A maid and a driver who came on most days of the last weeks, and a cook about whom the
    household has still to answer."""
    now = clock.now()
    begun = now - timedelta(days=40)
    today = datetime.combine(india_date(now), time(), INDIA)
    for number, name, kind, status, hour in (
        ("48213", "Sunita Kamble", "maid", "active", 8),
        ("70456", "Ramesh Yadav", "driver", "active", 9),
        ("35190", "Lata Shinde", "cook", "proposed", None),
    ):
        helper = Helper(
            **created(uow, clock), number=number, name=name, sort_key=name.lower(), kind=kind
        )
        uow.session.add(helper)
        uow.session.flush()
        link = HelperFlat(
            **created(uow, clock), helper_id=helper.id, unit_id=unit, occupancy_id=home,
            status=status, tell=True, started_at=begun if status == "active" else None,
        )  # fmt: skip
        uow.session.add(link)
        for ago in range(1, 39) if hour else ():
            day = today - timedelta(days=ago)
            # Not on Sundays, and now and then not at all.
            if day.weekday() == 6 or (ago + len(name)) % 11 == 0:
                continue
            came = day + timedelta(hours=hour or 0, minutes=ago * 7 % 25)
            missed = ago == 9
            uow.session.add(
                HelperStay(
                    **created(uow, clock), helper_id=helper.id, gate_id=gate, entered_at=came,
                    left_at=None if missed else came + timedelta(hours=2, minutes=ago * 5 % 40),
                    exit_missed=missed,
                )
            )  # fmt: skip
