"""The notice, what people agreed to, and the deletion of old data after two people decided it."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import delete, func, insert, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core.database import Base, Database, SocietyUnitOfWork
from app.core.tables import IdempotencyKey
from app.entrypoints.composition import OLD_RECORDS
from app.modules.notifications.infrastructure.tables import Delivery, Message
from app.modules.privacy.domain.retention import LEAST_DAYS, SUGGESTED_DAYS, OldKind, next_night
from app.modules.privacy.infrastructure.tables import DeletionRule
from app.modules.residency.infrastructure.tables import (
    Application,
    ApplicationStep,
    VerificationCheck,
)
from app.modules.visitors.infrastructure.helper_tables import Helper, HelperFlat, HelperStay
from app.modules.visitors.infrastructure.tables import GateEntry, Incident, Pass
from app.shared.dates import INDIA
from tests.conftest import FakeAccess, FakeClock, context_for
from tests.test_database_isolation import SOCIETY_TABLES, sample_rows
from tests.test_property import Office
from tests.town import BIMAL, DEVAN, Town, ok, refused

ADVICE = "Advocate R. Example, letter of 2 January 2027"
# Older than every period by the clock of the database, too.
LONG_AGO = datetime(2015, 3, 1, 9, 0, tzinfo=UTC)


class Records(Office):
    """An administrator and a secretary who propose, and a chairman who decides."""

    def __init__(self, town: Town) -> None:
        super().__init__(town)
        self.chair = town.person(DEVAN, self.society, "chairman")

    def rules(self) -> dict[str, Any]:
        return {one["kind"]: one for one in self.get("/deletion-rules")["items"]}

    def propose(self, kind: str = "visitors", days: int = 365) -> Any:
        body = {"kind": kind, "days": days, "advice": ADVICE}
        return self.post("/deletion-rules", body)

    def switch_on(self, kind: str = "visitors", days: int = 365) -> str:
        ok(self.propose(kind, days))
        rule = str(self.rules()[kind]["proposed"]["id"])
        ok(self.post(f"/deletion-rules/{rule}/approve", who=self.chair))
        return rule

    def keep(self, when: datetime) -> dict[str, Any]:
        """One row in every table of the society, all of the same age."""
        rows = sample_rows(self.society, FakeClock(when))
        # What the society has already, or what would be in the way of the rules under test.
        del rows["privacy.deletion_rule"], rows["privacy.deletion_run"]
        del rows["committee.office_holding"]
        rows["core.outbox_event"]["type"] = "system.old.v1"
        rows["visitors.helper_flat"] |= {"status": "ended", "ended_at": when}
        rows["visitors.helper_stay"] |= {"left_at": when}
        rows["visitors.incident"] |= {"closed_at": when, "outcome": "o"}
        rows["residency.application"] |= {
            "status": "rejected", "occupancy_id": None, "confirmed_at": when,
        }  # fmt: skip
        with self.town.app_db.society_transaction(context_for(self.society), FakeAccess()) as uow:
            for table in SOCIETY_TABLES:
                if table.fullname in rows:
                    uow.session.execute(insert(table).values(rows[table.fullname]))
        return rows

    def count(self, *tables: type[Base]) -> list[int]:
        with self.inside() as uow:
            return [uow.session.scalar(select(func.count()).select_from(t)) or 0 for t in tables]

    def inside(self, database: Database | None = None) -> Any:
        return (database or self.town.app_db).society_transaction(
            context_for(self.society), FakeAccess()
        )

    def night(self) -> None:
        self.town.clock.advance(timedelta(days=1))
        self.town.run_workers()


@pytest.fixture
def records(town: Town) -> Records:
    return Records(town)


# The notice and what people agree to


def test_reading_the_notice_is_recorded_once(records: Records) -> None:
    notice = records.get("/privacy-notice", records.chair)
    assert notice == {"version": 1, "seen_at": None, "deleted_after": []}
    for _ in range(2):
        ok(records.post("/privacy-notice/seen", {"version": 1}, records.chair))
    assert records.get("/privacy-notice", records.chair)["seen_at"]
    wrong = records.post("/privacy-notice/seen", {"version": 2}, records.chair)
    refused(wrong, 409, "privacy.notice_changed")
    shown = records.get("/consent-records")
    assert [(one["purpose"], one["decision"]) for one in shown["items"]] == [
        ("privacy_notice", "seen")
    ]
    assert (shown["people"], shown["informed"]) == (3, 1)


def test_sharing_a_number_is_a_consent_that_can_be_withdrawn(records: Records) -> None:
    _, bimal = records.with_login("Bimal", BIMAL)
    contact = records.get("/my-record", bimal)["contacts"][0]["id"]
    for choice in ("committee", "committee", "private"):
        path = f"/my-contact-points/{contact}"
        ok(bimal.inside(records.society, "PUT", path, {"visibility": choice}))
    shown = records.get("/consent-records")["items"]
    # A repeated tap is no decision.
    assert [(one["name"], one["decision"]) for one in shown] == [
        ("Bimal", "withdrawn"),
        ("Bimal", "given"),
    ]
    refused(bimal.inside(records.society, "GET", "/consent-records"), 403, "access.denied")


def test_a_consent_is_never_changed(records: Records) -> None:
    ok(records.post("/privacy-notice/seen", {"version": 1}))
    for statement in (
        "UPDATE people.consent_record SET at = now()",
        "DELETE FROM people.consent_record",
    ):
        with pytest.raises(DBAPIError, match="permission denied"):
            with records.inside() as uow:
                uow.session.execute(text(statement))


# Deciding


def test_nothing_is_deleted_until_two_people_decided(records: Records) -> None:
    records.keep(LONG_AGO)
    shown = records.rules()
    assert shown.keys() == set(OldKind)
    assert all(one["active"] is None and one["proposed"] is None for one in shown.values())
    assert (shown["visitors"]["older"], shown["visitors"]["counted_days"]) == (2, 365)
    ok(records.propose())
    refused(records.propose(), 409, "privacy.already_proposed")
    records.night()
    assert records.count(GateEntry, Pass) == [1, 1]


def test_only_the_chairman_decides_and_with_a_second_factor(records: Records) -> None:
    ok(records.propose())
    rule = records.rules()["visitors"]["proposed"]["id"]
    for who in (records.admin, records.secretary):
        refused(records.post(f"/deletion-rules/{rule}/approve", who=who), 403, "access.denied")
    records.town.second_factor(records.chair.session_id, fresh=False)
    stale = records.post(f"/deletion-rules/{rule}/approve", who=records.chair)
    refused(stale, 401, "auth.step_up_needed")
    records.town.second_factor(records.chair.session_id, fresh=True)
    ok(records.post(f"/deletion-rules/{rule}/approve", who=records.chair))
    refused(
        records.post(f"/deletion-rules/{rule}/approve", who=records.chair), 409, "privacy.not_open"
    )
    active = records.rules()["visitors"]["active"]
    assert (active["days"], active["advice"]) == (365, ADVICE)
    assert records.get("/privacy-notice")["deleted_after"] == [{"kind": "visitors", "days": 365}]
    assert records.town.audited(records.society)[-2:] == [
        "privacy.deletion.proposed",
        "privacy.deletion.approved",
    ]


def test_somebody_with_both_offices_cannot_decide_alone(town: Town) -> None:
    records = Office(town)
    both = town.person(DEVAN, records.society, "society_admin", "chairman")
    ok(records.post("/deletion-rules", {"kind": "messages", "days": 400, "advice": ADVICE}, both))
    rules = {one["kind"]: one for one in records.get("/deletion-rules")["items"]}
    rule = rules["messages"]["proposed"]["id"]
    own = records.post(f"/deletion-rules/{rule}/approve", who=both)
    refused(own, 403, "privacy.second_person_needed")
    # The database says the same.
    with pytest.raises(IntegrityError, match="second_person"):
        with town.app_db.society_transaction(context_for(records.society), FakeAccess()) as uow:
            uow.session.execute(update(DeletionRule).values(decided_by=DeletionRule.proposed_by))


def test_less_than_a_year_is_refused_everywhere(records: Records) -> None:
    refused(records.propose(days=30), 422, "request.invalid")
    row = sample_rows(records.society, FakeClock())["privacy.deletion_rule"] | {"days": 364}
    with pytest.raises(IntegrityError, match="ck_deletion_rule_days"):
        with records.inside() as uow:
            uow.session.execute(insert(DeletionRule).values(row))
    # A period cannot be shortened after it was approved.
    records.switch_on()
    with pytest.raises(DBAPIError, match="permission denied"):
        with records.inside() as uow:
            uow.session.execute(update(DeletionRule).values(days=3000))
    assert min(SUGGESTED_DAYS.values()) >= LEAST_DAYS


def test_a_new_period_takes_the_place_of_the_old_one(records: Records) -> None:
    first = records.switch_on(days=365)
    second = records.switch_on(days=800)
    assert first != second
    shown = records.rules()["visitors"]
    assert (shown["active"]["id"], shown["active"]["days"], shown["proposed"]) == (
        second,
        800,
        None,
    )


# Deleting


def test_every_kind_is_deleted_and_nothing_else(records: Records) -> None:
    records.keep(LONG_AGO)
    everything = [
        table
        for table in SOCIETY_TABLES
        if not table.fullname.startswith(("audit", "core.o", "core.p"))
    ]

    def left() -> dict[str, int]:
        with records.inside() as uow:
            return {
                table.fullname: uow.session.execute(
                    select(func.count()).select_from(table)
                ).scalar_one()
                for table in everything
            }

    before, older = left(), {kind: one["older"] for kind, one in records.rules().items()}
    for kind in OldKind:
        records.switch_on(kind, 365)
    # Not at once: there is time to change one's mind.
    records.town.run_workers()
    assert left()["visitors.gate_entry"] == 1
    records.night()
    after = left()
    gone = {name for name, count in before.items() if after[name] < count}
    assert gone == {
        "core.idempotency_key",
        "notifications.delivery",
        "notifications.message",
        "residency.application",
        "residency.application_step",
        "residency.verification_check",
        "visitors.gate_entry",
        "visitors.helper",
        "visitors.helper_flat",
        "visitors.helper_stay",
        "visitors.incident",
        "visitors.pass",
    }
    with records.inside(records.town.app_db) as uow:
        found = uow.session.execute(text("SELECT kind, removed FROM privacy.deletion_run"))
        runs = {one.kind: one.removed for one in found}
    # What people were shown is what went.
    assert runs == older


def test_young_open_and_proving_records_stay(records: Records) -> None:
    records.keep(LONG_AGO)
    now = records.town.clock.now()
    with records.inside() as uow:
        uow.session.execute(update(GateEntry).values(updated_at=now - timedelta(days=364)))
        uow.session.execute(
            update(Incident).values(closed_at=None, outcome=None, updated_at=LONG_AGO)
        )
        uow.session.execute(update(Application).values(status="under_verification"))
        proof = sample_rows(records.society, FakeClock(LONG_AGO))
        message = proof["notifications.message"] | {"source_type": "announcements.notice"}
        uow.session.execute(insert(Message).values(message))
        uow.session.execute(insert(Delivery).values(proof["notifications.delivery"]))
    for kind in OldKind:
        records.switch_on(kind)
    records.night()
    # The pass stays with its entry, and the notice with the proof of whom it reached.
    assert records.count(GateEntry, Pass, Incident, Application, Message, Delivery) == [1] * 6
    assert records.count(ApplicationStep, VerificationCheck, IdempotencyKey) == [1, 1, 0]


def test_helpers_go_only_when_nothing_of_them_is_needed(records: Records) -> None:
    records.keep(LONG_AGO)
    records.switch_on("helpers")
    # Still working for a home: the old stay goes, and the person and the link remain.
    with records.inside() as uow:
        uow.session.execute(update(HelperFlat).values(status="active", ended_at=None))
    records.night()
    assert records.count(HelperStay, HelperFlat, Helper) == [0, 1, 1]
    # No longer, but the office has a reason not to let them in again.
    with records.inside() as uow:
        uow.session.execute(update(HelperFlat).values(status="ended", ended_at=LONG_AGO))
        uow.session.execute(update(Helper).values(ended_at=LONG_AGO, ended_reason="Theft"))
    records.night()
    assert records.count(HelperStay, HelperFlat, Helper) == [0, 0, 1]
    with pytest.raises(DBAPIError, match="is kept"):
        with records.inside(records.town.retention_db) as uow:
            delete_all(uow, Helper)


def test_it_goes_on_each_night_until_somebody_stops_it(records: Records) -> None:
    rule = records.switch_on()
    records.night()
    records.keep(LONG_AGO)
    records.night()
    assert records.count(GateEntry, Pass) == [0, 0]
    stopper = records.town.person("9000000009", records.society, "society_admin")
    stopped = records.post(f"/deletion-rules/{rule}/stop", {"reason": "Police asked"}, stopper)
    assert ok(stopped).json()["items"][0]["active"] is None
    runs = records.get("/deletion-runs", stopper)["items"]
    assert [(one["kind"], one["removed"]) for one in runs] == [("visitors", 2)]
    records.night()
    # The event that was already waiting did nothing and planned nothing.
    records.town.clock.advance(timedelta(days=3))
    assert records.town.run_workers() == 0


def test_a_repeated_event_does_not_start_a_second_chain(records: Records) -> None:
    records.switch_on()
    records.town.clock.advance(timedelta(days=1))
    with records.inside() as uow:
        event = uow.session.execute(
            text("SELECT id, payload FROM core.outbox_event WHERE type = 'privacy.deletion_due.v1'")
        ).one()
        sent_again = sample_rows(records.society, records.town.clock)["core.outbox_event"] | {
            "type": "privacy.deletion_due.v1",
            "payload": event.payload,
        }
        uow.session.execute(insert(Base.metadata.tables["core.outbox_event"]).values(sent_again))
        uow.session.execute(
            insert(Base.metadata.tables["core.outbox_dispatch"]).values(
                event_id=sent_again["id"], society_id=records.society, queue="bulk",
                event_type="privacy.deletion_due.v1", created_at=records.town.clock.now(),
                next_attempt_at=records.town.clock.now(),
            )
        )  # fmt: skip
    records.town.run_workers()
    records.town.clock.advance(timedelta(days=1))
    assert records.town.run_workers() == 1


def test_the_next_night_is_never_today() -> None:
    for hour in (1, 12, 23):
        now = datetime(2027, 1, 15, hour, tzinfo=INDIA)
        assert next_night(now) == datetime(2027, 1, 16, 2, 30, tzinfo=INDIA)


# What the database itself refuses


def delete_all(uow: SocietyUnitOfWork, table: type[Base]) -> None:
    uow.session.execute(delete(table), execution_options={"synchronize_session": False})


def test_the_database_wants_a_decision_and_the_age(records: Records) -> None:
    records.keep(LONG_AGO)
    retention = records.town.retention_db
    with pytest.raises(DBAPIError, match="No active decision to delete visitors"):
        with records.inside(retention) as uow:
            delete_all(uow, GateEntry)
    ok(records.propose())
    with pytest.raises(DBAPIError, match="No active decision"):
        with records.inside(retention) as uow:
            delete_all(uow, GateEntry)
    records.switch_on("incidents")
    with records.inside() as uow:
        # By the clock of the database, whatever the program thinks the time is.
        uow.session.execute(update(Incident).values(updated_at=func.now() - timedelta(days=364)))
    with pytest.raises(DBAPIError, match="is not old enough"):
        with records.inside(retention) as uow:
            delete_all(uow, Incident)


def test_the_database_keeps_what_must_stay(records: Records) -> None:
    records.keep(LONG_AGO)
    for kind in ("incidents", "applications"):
        records.switch_on(kind)
    with records.inside() as uow:
        uow.session.execute(update(Incident).values(closed_at=None, outcome=None))
        uow.session.execute(update(Application).values(status="under_verification"))
    for table in (Incident, Application):
        with pytest.raises(DBAPIError, match="is kept"):
            with records.inside(records.town.retention_db) as uow:
                delete_all(uow, table)


def test_the_deleting_role_cannot_leave_its_society_or_touch_other_tables(
    records: Records,
) -> None:
    records.keep(LONG_AGO)
    records.switch_on()
    other = records.town.society("Lake View")
    retention = records.town.retention_db
    with retention.society_transaction(context_for(other), FakeAccess()) as uow:
        delete_all(uow, GateEntry)
    assert records.count(GateEntry) == [1]
    deletable = {
        "core.idempotency_key", "notifications.delivery", "notifications.message",
        "residency.application", "residency.application_step", "residency.verification_check",
        "visitors.gate_entry", "visitors.helper", "visitors.helper_flat", "visitors.helper_stay",
        "visitors.incident", "visitors.pass",
    }  # fmt: skip
    with retention.transaction() as session:
        allowed = set(
            session.scalars(
                text(
                    "SELECT table_schema || '.' || table_name FROM"
                    " information_schema.role_table_grants"
                    " WHERE grantee = 'retention' AND privilege_type = 'DELETE'"
                )
            )
        )
    assert allowed == deletable


def test_every_kind_has_one_module() -> None:
    assert {one.kind for one in OLD_RECORDS} == set(OldKind)
    assert len(OLD_RECORDS) == len(OldKind)
