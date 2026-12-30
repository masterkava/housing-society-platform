"""The gate: who is asked, who may come in on whose word, and what each person sees of it."""

import uuid
from datetime import timedelta
from typing import Any

import pytest

from app.modules.access.domain.catalogue import RoleKey
from app.modules.visitors.domain.visits import (
    NEXT,
    OVER,
    EntryBasis,
    NoAnswer,
    VisitStatus,
    override_by,
)
from tests.test_property import EVA, Office
from tests.town import ASHA, BIMAL, DEVAN, Resident, Town, ok, refused

GURU = "9000000006"
FAY = "9000000007"
SPOKE = {"reason": "Spoke to the flat on the intercom"}


class Gate(Office):
    """Flat A-101, where Bimal lives with the app, and a guard at the gate."""

    def __init__(self, town: Town) -> None:
        super().__init__(town)
        self.unit = self.flat()
        self.bimal_party, self.bimal = self.with_login("Bimal", BIMAL)
        self.home = self.move_in(self.unit, self.bimal_party)
        self.guard = town.person(GURU, self.society, "security_guard")

    def do(self, path: str, body: Any = None, who: Resident | None = None, key: str = "") -> Any:
        """Sent as the app does, with a key of its own for each tap."""
        who = who or self.guard
        return who.client.request(
            "POST",
            f"/api/v1/societies/{self.society}{path}",
            json=body,
            headers={
                "Authorization": f"Bearer {who.token}",
                "Idempotency-Key": key or uuid.uuid4().hex,
            },
        )

    def arrives(self, kind: str = "guest", **extra: Any) -> Any:
        body = {"kind": kind, "unit_id": self.unit, "visitor_name": "Ravi", **extra}
        return ok(self.do("/gate/visits", body)).json()

    def move(self, visit: Any, to: str, **extra: Any) -> Any:
        return self.do(f"/gate/visits/{visit['id']}/move", {"to": to, **extra})

    def answer(self, visit: Any, answer: str, who: Resident | None = None) -> Any:
        return self.post(f"/visits/{visit['id']}/answer", {"answer": answer}, who or self.bimal)

    def expect(self, home: str | None = None, who: Resident | None = None, **extra: Any) -> Any:
        now = self.town.clock.now()
        body = {
            "visitor_name": "Meera",
            "valid_from": now.isoformat(),
            "valid_until": (now + timedelta(hours=6)).isoformat(),
            **extra,
        }
        path = f"/occupancies/{home or self.home}/visitor-passes"
        return self.post(path, body, who or self.bimal)

    def board(self) -> Any:
        return self.get("/gate", self.guard)

    def seen(self, visit: Any) -> Any:
        return next(one for one in self.board()["visits"] if one["id"] == visit["id"])

    def inbox(self, who: Resident) -> list[tuple[str, str]]:
        return [(one["title"], one["body"]) for one in self.get("/my-notifications", who)["items"]]


@pytest.fixture
def gate(town: Town) -> Gate:
    return Gate(town)


# The rules on their own


def test_every_state_has_an_end() -> None:
    for status in VisitStatus:
        assert (status in OVER) == (not NEXT.get(status))


def test_silence_is_never_an_approval() -> None:
    assert override_by(NoAnswer.CALL, was_asked=True) is EntryBasis.CALLED
    assert override_by(NoAnswer.SUPERVISOR, was_asked=True) is EntryBasis.SUPERVISOR
    assert override_by(NoAnswer.REFUSE, was_asked=True) is None
    # Nobody there has the app, so there was no question that could be left open.
    assert override_by(NoAnswer.REFUSE, was_asked=False) is EntryBasis.CALLED


# Asking the household


def test_a_guest_waits_for_the_answer_and_comes_in(gate: Gate) -> None:
    visit = gate.arrives(people_count=2, vehicle_number="mh 12 ab 1234")
    assert (visit["status"], visit["basis"]) == ("waiting", None)
    assert (visit["host"], visit["vehicle_number"]) == ("Bimal", "MH12AB1234")
    assert gate.inbox(gate.bimal) == [("Ravi is at the gate", "For A-101. Let them in?")]
    gate.town.run_workers()
    (alert,) = gate.town.phones.alerts
    assert alert.user_account_id == gate.bimal.user_id
    assert "Ravi" not in alert.text

    (open_visit,) = gate.get("/my-visitors", gate.bimal)["open"]
    assert (open_visit["id"], open_visit["status"]) == (visit["id"], "waiting")
    answered = ok(gate.answer(visit, "let_in")).json()
    assert (answered["status"], answered["basis"]) == ("approved", "resident")
    # The question is gone from the inbox.
    assert gate.inbox(gate.bimal) == []
    refused(gate.answer(visit, "refuse"), 409, "visitors.not_now")

    assert ok(gate.move(visit, "inside")).json()["status"] == "inside"
    # A second tap changes nothing.
    assert ok(gate.move(visit, "inside")).json()["entered_at"]
    assert ok(gate.move(visit, "left")).json()["ended_at"]
    refused(gate.move(visit, "inside"), 409, "visitors.not_now")
    # The one who answered needs no message that the visitor came in.
    assert gate.inbox(gate.bimal) == []
    (past,) = gate.get("/my-visits", gate.bimal)["items"]
    assert past["status"] == "left"


def test_a_refused_visitor_can_only_go(gate: Gate) -> None:
    visit = gate.arrives()
    ok(gate.answer(visit, "refuse"))
    assert gate.seen(visit)["without_answer"] is None
    refused(gate.move(visit, "inside", **SPOKE), 409, "visitors.not_now")
    ok(gate.move(visit, "gone"))
    (row,) = gate.get("/visits")["items"]
    assert (row["status"], row["recorded_by"] is not None) == ("gone", True)


def test_without_an_answer_the_guard_calls_and_says_so(gate: Gate) -> None:
    visit = gate.arrives()
    gate.town.clock.advance(timedelta(minutes=2))
    gate.town.run_workers()
    assert gate.seen(visit)["status"] == "waiting"
    gate.town.clock.advance(timedelta(minutes=2))
    gate.town.run_workers()
    late = gate.seen(visit)
    assert (late["status"], late["without_answer"]) == ("unanswered", "called")

    missing = refused(gate.move(visit, "inside"), 422, "request.invalid")
    assert missing["errors"][0]["field"] == "body.reason"
    inside = ok(gate.move(visit, "inside", **SPOKE)).json()
    assert (inside["status"], inside["basis"]) == ("inside", "called")
    # The household learns of it, and the office can look for it.
    assert gate.inbox(gate.bimal) == [("Ravi came in", "On the way to A-101.")]
    (flagged,) = gate.get("/visits?show=without_answer")["items"]
    assert flagged["reason"] == SPOKE["reason"]
    assert "visitors.visit.let_in_without_answer" in gate.town.audited(gate.society)


def test_a_late_answer_still_counts(gate: Gate) -> None:
    visit = gate.arrives()
    gate.town.clock.advance(timedelta(minutes=4))
    gate.town.run_workers()
    assert ok(gate.answer(visit, "let_in")).json()["status"] == "approved"


def test_an_answer_in_time_is_not_overtaken_by_the_clock(gate: Gate) -> None:
    visit = gate.arrives()
    ok(gate.answer(visit, "refuse"))
    gate.town.clock.advance(timedelta(minutes=4))
    gate.town.run_workers()
    assert gate.seen(visit)["status"] == "refused"


def test_the_society_can_forbid_entry_without_an_answer(gate: Gate) -> None:
    ok(gate.admin.inside(
        gate.society, "PUT", "/gate-settings", {"no_answer": "refuse", "answer_minutes": 1}
    ))  # fmt: skip
    visit = gate.arrives()
    assert visit["without_answer"] is None
    refused(gate.move(visit, "inside", **SPOKE), 409, "visitors.not_allowed_in")

    version = gate.get("/gate-settings")["version"]
    body = {"version": version, "no_answer": "supervisor", "answer_minutes": 1}
    ok(gate.admin.inside(gate.society, "PUT", "/gate-settings", body))
    refused(gate.admin.inside(gate.society, "PUT", "/gate-settings", body), 409, "resource.changed")
    assert ok(gate.move(visit, "inside", **SPOKE)).json()["basis"] == "supervisor"


def test_a_flat_without_the_app_is_called(gate: Gate) -> None:
    unit = gate.flat("A-102")
    gate.move_in(unit, gate.party("Old Tenant"))
    visit = gate.arrives(unit_id=unit)
    assert (visit["status"], visit["answer_by"], visit["without_answer"]) == (
        "unanswered",
        None,
        "called",
    )
    empty = gate.arrives(unit_id=gate.flat("A-103"))
    assert (empty["status"], empty["host"]) == ("unanswered", None)


def test_two_households_in_one_flat_do_not_learn_about_each_other(gate: Gate) -> None:
    unit = gate.flat("A-104")
    (one, eva), (two, devan) = gate.with_login("Eva", EVA), gate.with_login("Devan", DEVAN)
    home = gate.move_in(unit, one)
    both = ok(
        gate.post(
            f"/units/{unit}/occupancies",
            {"kind": "let", "primary_party_id": two["id"], "since": "2026-01-01", "household": 2},
        )
    )
    assert len(both.json()["occupancies"]) == 2
    (flat,) = gate.get("/gate/flats?q=A-104", gate.guard)["items"]
    assert {one["host"] for one in flat["households"]} == {"Eva", "Devan"}
    body = {"kind": "guest", "unit_id": unit, "visitor_name": "Ravi"}
    problem = refused(gate.do("/gate/visits", body), 422, "request.invalid")
    assert problem["errors"][0]["code"] == "choose_household"
    visit = gate.arrives(unit_id=unit, occupancy_id=home)
    assert len(gate.inbox(eva)) == 1
    assert gate.inbox(devan) == []
    refused(gate.answer(visit, "let_in", devan), 403, "access.denied")
    # A household of another flat.
    refused(gate.do("/gate/visits", {**body, "occupancy_id": gate.home}), 404, "resource.not_found")


def test_a_repeated_tap_records_one_visitor(gate: Gate) -> None:
    body = {"kind": "guest", "unit_id": gate.unit, "visitor_name": "Ravi"}
    first = ok(gate.do("/gate/visits", body, key="one-tap-0001")).json()
    assert ok(gate.do("/gate/visits", body, key="one-tap-0001")).json()["id"] == first["id"]
    assert len(gate.board()["visits"]) == 1


def test_nobody_waits_who_must_not_wait(gate: Gate) -> None:
    ambulance = gate.arrives("emergency", visitor_name=None, company="Ambulance")
    assert (ambulance["status"], ambulance["basis"]) == ("inside", "emergency")
    assert gate.inbox(gate.bimal)[0][0] == "Ambulance came in"
    plumber = gate.arrives("service", unit_id=None, visitor_name="Raju", company="Lift repair")
    assert (plumber["status"], plumber["basis"]) == ("inside", "society")
    nameless = gate.do("/gate/visits", {"kind": "guest", "unit_id": gate.unit})
    assert refused(nameless, 422, "request.invalid")["errors"][0]["field"] == "body.visitor_name"


# Deliveries


def test_a_parcel_stays_at_the_gate_until_it_is_collected(gate: Gate) -> None:
    visit = gate.arrives("delivery", visitor_name=None, company="Zomato")
    assert gate.inbox(gate.bimal)[0][0] == "Zomato is at the gate"
    assert ok(gate.answer(visit, "leave_at_gate")).json()["status"] == "keep_parcel"
    ok(gate.move(visit, "at_gate"))
    assert gate.inbox(gate.bimal) == [("A parcel is at the gate", "The guard keeps it for A-101.")]
    ok(gate.move(visit, "collected"))
    assert gate.inbox(gate.bimal) == []
    guest = gate.arrives()
    refused(gate.answer(guest, "leave_at_gate"), 422, "request.invalid")
    refused(gate.move(guest, "at_gate"), 409, "visitors.not_now")


@pytest.mark.parametrize(
    ("choice", "status"), [("let_in", "approved"), ("leave_at_gate", "keep_parcel")]
)
def test_a_household_decides_once_for_all_deliveries(gate: Gate, choice: str, status: str) -> None:
    path = f"/occupancies/{gate.home}/delivery-choice"
    for one in ("ask", choice):
        ok(gate.bimal.inside(gate.society, "PUT", path, {"choice": one}))
    assert gate.get("/my-visitors", gate.bimal)["homes"][0]["deliveries"] == choice
    visit = gate.arrives("delivery", visitor_name=None)
    assert (visit["status"], visit["basis"]) == (status, "choice")
    assert gate.inbox(gate.bimal) == []
    # Guests are still asked about.
    assert gate.arrives()["status"] == "waiting"


# Expected visitors


def test_a_party_comes_in_on_one_pass_in_parts(gate: Gate) -> None:
    made = ok(gate.expect(people_count=3)).json()
    (expected,) = gate.board()["expected"]
    assert "code" not in expected
    found = ok(gate.do("/gate/code-checks", {"code": made["code"]})).json()
    assert (found["id"], found["people_left"], found["host"]) == (made["id"], 3, "Bimal")
    enter = f"/gate/passes/{made['id']}/enter"
    first = ok(gate.do(enter, {"people_count": 2, "vehicle_number": "MH-01-X-1"})).json()
    assert (first["status"], first["basis"], first["visitor_name"]) == ("inside", "pass", "Meera")
    assert gate.inbox(gate.bimal) == [("Meera came in", "On the way to A-101.")]
    too_many = refused(gate.do(enter, {"people_count": 2}), 422, "request.invalid")
    assert too_many["errors"][0]["code"] == "more_than_expected"
    ok(gate.do(enter, {"people_count": 1}))
    refused(gate.do(enter, {"people_count": 1}), 409, "visitors.pass_not_valid")
    refused(gate.do("/gate/code-checks", {"code": made["code"]}), 404, "resource.not_found")
    assert gate.board()["expected"] == []


def test_a_pass_holds_only_in_its_time(gate: Gate) -> None:
    now = gate.town.clock.now()
    later = ok(
        gate.expect(
            valid_from=(now + timedelta(hours=2)).isoformat(),
            valid_until=(now + timedelta(hours=4)).isoformat(),
        )
    ).json()
    enter = f"/gate/passes/{later['id']}/enter"
    assert len(gate.board()["expected"]) == 1
    refused(gate.do(enter, {}), 409, "visitors.pass_not_valid")
    gate.town.clock.advance(timedelta(hours=5))
    # Tokens last for minutes, so everybody signs in again.
    gate.guard = gate.town.person(GURU)
    refused(gate.do(enter, {}), 409, "visitors.pass_not_valid")
    refused(gate.do("/gate/code-checks", {"code": later["code"]}), 404, "resource.not_found")


def test_a_pass_has_limits(gate: Gate) -> None:
    now = gate.town.clock.now()
    for start, end, code in (
        (0, 25, "one_day"),
        (2, 1, "before_start"),
        (800, 801, "too_far_ahead"),
    ):
        wrong = gate.expect(
            valid_from=(now + timedelta(hours=start)).isoformat(),
            valid_until=(now + timedelta(hours=end)).isoformat(),
        )
        assert refused(wrong, 422, "request.invalid")["errors"][0]["code"] == code
    codes = {ok(gate.expect()).json()["code"] for _ in range(20)}
    assert len(codes) == 20
    refused(gate.expect(), 409, "visitors.too_many_passes")


def test_a_cancelled_pass_opens_nothing(gate: Gate) -> None:
    made = ok(gate.expect()).json()
    cancel = f"/visitor-passes/{made['id']}/cancel"
    ok(gate.post(cancel, who=gate.bimal))
    refused(gate.post(cancel, who=gate.bimal), 409, "visitors.not_now")
    refused(gate.do("/gate/code-checks", {"code": made["code"]}), 404, "resource.not_found")
    refused(gate.do(f"/gate/passes/{made['id']}/enter", {}), 409, "visitors.pass_not_valid")


def test_whoever_moves_out_takes_their_visitors_along(gate: Gate) -> None:
    made = ok(gate.expect()).json()
    visit = gate.arrives()
    ok(gate.answer(visit, "let_in"))
    ok(gate.move(visit, "inside"))
    ok(gate.move(visit, "left"))
    ok(gate.post(f"/occupancies/{gate.home}/end", {"on": "2027-01-15", "reason": "Lease over"}))
    eva_party, eva = gate.with_login("Eva", EVA)
    gate.move_in(gate.unit, eva_party, since="2027-01-15")
    assert gate.board()["expected"] == []
    refused(gate.do(f"/gate/passes/{made['id']}/enter", {}), 409, "visitors.pass_not_valid")
    for who in (eva, gate.bimal):
        assert gate.get("/my-visits", who)["items"] == []
        assert gate.get("/my-visitors", who)["passes"] == []
    assert gate.seen(visit)["host"] is None


# Who sees what

GUARD_SEES = {
    "visits": {
        "id", "kind", "status", "visitor_name", "company", "people_count", "vehicle_number",
        "unit_label", "building", "host", "arrived_at", "answer_by", "basis", "without_answer",
        "entered_at", "ended_at",
    },
    "expected": {
        "id", "kind", "visitor_name", "people_left", "vehicle_number", "unit_label", "building",
        "host", "valid_from", "valid_until",
    },
}  # fmt: skip


def test_a_guard_sees_only_what_the_gate_needs(gate: Gate) -> None:
    """RBAC_SECURITY.md section 6. A new field here is a decision and not an accident."""
    ok(gate.expect())
    gate.arrives()
    board = gate.board()
    for part, fields in GUARD_SEES.items():
        assert set(board[part][0]) == fields
    (flat,) = gate.get("/gate/flats?q=A-101", gate.guard)["items"]
    assert set(flat) == {"unit_id", "label", "building", "households"}
    assert set(flat["households"][0]) == {"occupancy_id", "host"}
    # Not by the name of somebody.
    assert gate.get("/gate/flats?q=Bimal", gate.guard)["items"] == []
    for path in ("/visits", "/units", "/parties", "/incidents", "/gate-settings"):
        refused(gate.guard.inside(gate.society, "GET", path), 403, "access.denied")


def test_a_guard_does_not_see_earlier_shifts(gate: Gate) -> None:
    visit = gate.arrives()
    ok(gate.move(visit, "gone"))
    gate.town.clock.advance(timedelta(hours=13))
    gate.guard = gate.town.person(GURU)
    assert gate.board()["visits"] == []
    refused(gate.move(visit, "gone"), 404, "resource.not_found")


def test_an_owner_who_let_the_flat_does_not_see_the_tenants_visitors(gate: Gate) -> None:
    party, owner = gate.with_login("Eva", EVA)
    ok(gate.own(gate.unit, party))
    visit = gate.arrives()
    assert gate.get("/my-visitors", owner) == {"homes": [], "open": [], "passes": []}
    refused(gate.answer(visit, "let_in", owner), 403, "access.denied")
    refused(gate.expect(who=owner), 403, "access.denied")


def test_family_may_open_the_door(gate: Gate) -> None:
    party, fay = gate.with_login("Fay", FAY)
    body = {"party_id": party["id"], "relationship": "spouse"}
    ok(gate.post(f"/occupancies/{gate.home}/occupants", body))
    visit = gate.arrives()
    assert len(gate.inbox(fay)) == 1
    ok(gate.answer(visit, "let_in", fay))
    ok(gate.expect(who=fay))


def test_the_office_never_answers_for_a_household(gate: Gate) -> None:
    visit = gate.arrives()
    refused(gate.answer(visit, "let_in", gate.admin), 403, "access.denied")
    refused(gate.answer({"id": uuid.uuid7()}, "let_in"), 403, "access.denied")


def test_the_office_looks_visitors_up_and_that_is_recorded(gate: Gate) -> None:
    first, second = gate.arrives(), gate.arrives(visitor_name="Second")
    page = gate.get("/visits?limit=1")
    assert [one["id"] for one in page["items"]] == [second["id"]]
    rest = gate.get(f"/visits?limit=1&cursor={page['next_cursor']}")
    assert [one["id"] for one in rest["items"]] == [first["id"]]
    assert gate.town.audited(gate.society).count("visitors.log.read") == 1
    ok(gate.answer(first, "let_in"))
    ok(gate.move(first, "inside"))
    assert [one["id"] for one in gate.get("/visits?show=inside")["items"]] == [first["id"]]
    assert len(gate.get(f"/visits?unit_id={gate.unit}&day=2027-01-15")["items"]) == 2
    assert gate.get("/visits?day=2027-01-14")["items"] == []
    for _ in range(2):
        # A number that signs in seldom is asked who it is, so it does so in between.
        gate.town.clock.advance(timedelta(days=46))
        gate.admin = gate.town.person(ASHA)
    assert gate.get("/visits")["items"] == []


# Gates and incidents


def test_gates_have_names_and_can_be_closed(gate: Gate) -> None:
    main = ok(gate.post("/gates", {"name": "Main gate"})).json()
    taken = gate.post("/gates", {"name": "main  gate"})
    assert refused(taken, 422, "request.invalid")["errors"][0]["code"] == "name_taken"
    visit = gate.arrives(gate_id=main["id"])
    assert gate.get("/visits")["items"][0]["gate"] == "Main gate"
    path, body = f"/gates/{main['id']}", {"version": 1, "name": "Main gate", "in_use": False}
    assert ok(gate.admin.inside(gate.society, "PUT", path, body)).json()["in_use"] is False
    assert gate.board()["gates"] == []
    late = {"kind": "guest", "unit_id": gate.unit, "visitor_name": "Raju", "gate_id": main["id"]}
    refused(gate.do("/gate/visits", late), 409, "visitors.gate_closed")
    ok(gate.move(visit, "gone"))


def test_a_guard_reports_and_the_secretary_closes(gate: Gate) -> None:
    body = {"kind": "stranger", "description": "A person tried several doors"}
    made = ok(gate.do("/gate/incidents", body)).json()
    assert [one["id"] for one in gate.get("/gate/incidents", gate.guard)["items"]] == [made["id"]]
    (row,) = gate.get("/incidents")["items"]
    assert (row["description"], row["outcome"]) == (body["description"], None)
    close = f"/incidents/{made['id']}/close"
    refused(gate.post(close, {"outcome": "Police told"}), 403, "access.denied")
    done = ok(gate.post(close, {"outcome": "Police told"}, gate.secretary)).json()
    assert (done["outcome"], done["closed_at"] is not None) == ("Police told", True)
    refused(gate.post(close, {"outcome": "Again"}, gate.secretary), 409, "visitors.not_now")


def test_a_guard_works_for_the_whole_society(gate: Gate) -> None:
    roles = gate.get("/roles")["items"]
    assert not next(r for r in roles if r["role"] == RoleKey.SECURITY_GUARD)["for_one_building"]


def test_the_gate_works_in_a_suspended_society(gate: Gate) -> None:
    gate.town.set_status(gate.society, "suspended")
    visit = gate.arrives()
    ok(gate.answer(visit, "let_in"))
    ok(gate.move(visit, "inside"))
