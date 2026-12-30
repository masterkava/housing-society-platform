"""Maids, cooks and drivers: who lets them in, who is told, and who sees when they came."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.modules.visitors.domain.helpers import clock_time, exit_was_missed, month_of
from tests.test_property import EVA
from tests.test_visitors import FAY, GURU, Gate
from tests.town import ASHA, BIMAL, DEVAN, Resident, Town, ok, refused

NOW = datetime(2027, 1, 15, 10, 0, tzinfo=UTC)


class Help(Gate):
    """Bimal lives in A-101 with the app, and a guard is at the gate."""

    def add(self, name: str = "Sunita", kind: str = "maid", **who: Any) -> Any:
        path = f"/occupancies/{who.get('home', self.home)}/helpers"
        return self.post(path, {"name": name, "kind": kind}, who.get("by", self.bimal))

    def join(self, home: str, number: str, by: Resident) -> Any:
        return self.post(f"/occupancies/{home}/helper-links", {"number": number}, by)

    def helpers(self, search: str = "") -> Any:
        return self.get(f"/gate/helpers{f'?q={search}' if search else ''}", self.guard)

    def id_of(self, helper: Any) -> str:
        found = self.helpers(helper["number"])
        (one,) = found["inside"] + found["others"]
        return str(one["id"])

    def comes(self, helper_id: str, key: str = "", **body: Any) -> Any:
        return self.do(f"/gate/helpers/{helper_id}/enter", body, key=key)

    def leaves(self, helper_id: str, **body: Any) -> Any:
        return self.do(f"/gate/helpers/{helper_id}/leave", body)

    def mine(self, who: Resident | None = None) -> list[Any]:
        return list(self.get("/my-helpers", who or self.bimal)["helpers"])

    def month(self, link: Any, month: str = "2027-01", who: Resident | None = None) -> Any:
        return self.get(f"/helper-links/{link['id']}/attendance?month={month}", who or self.bimal)

    def later(self, **delta: float) -> None:
        """Tokens last for minutes, so everybody signs in again."""
        self.town.clock.advance(timedelta(**delta))
        self.guard, self.bimal = self.town.person(GURU), self.town.person(BIMAL)
        self.admin = self.town.person(ASHA)

    def second_home(self) -> tuple[str, Resident]:
        party, eva = self.with_login("Eva", EVA)
        return self.move_in(self.flat("A-102"), party), eva


@pytest.fixture
def place(town: Town) -> Help:
    return Help(town)


# The rules on their own


def test_days_and_months_are_those_of_india() -> None:
    late = datetime(2027, 1, 15, 18, 25, tzinfo=UTC)  # 11:55 pm in India
    assert not exit_was_missed(NOW, late)
    assert exit_was_missed(late, late + timedelta(minutes=10))
    assert [str(day) for day in month_of("2026-12")] == ["2026-12-01", "2027-01-01"]
    assert (clock_time(late), clock_time(late + timedelta(minutes=10))) == ("11:55 pm", "12:05 am")
    assert clock_time(datetime(2027, 1, 15, 6, 30, tzinfo=UTC)) == "12:00 pm"


# At the gate


def test_a_helper_comes_and_goes_with_one_tap_each(place: Help) -> None:
    link = ok(place.add()).json()
    assert (link["status"], link["tell"], link["latest"]) == ("active", True, None)
    (waiting,) = place.helpers()["others"]
    assert (waiting["name"], waiting["flats"], waiting["entered_at"]) == ("Sunita", ["A-101"], None)

    inside = ok(place.comes(waiting["id"])).json()
    assert (inside["entered_at"] is not None, inside["left_at"]) == (True, None)
    assert place.inbox(place.bimal) == [
        ("Sunita came in", f"At the gate at {clock_time(place.town.clock.now())}.")
    ]
    place.town.run_workers()
    (alert,) = place.town.phones.alerts
    assert (alert.user_account_id, "Sunita" in alert.text) == (place.bimal.user_id, False)
    board = place.helpers()
    assert (len(board["inside"]), board["others"]) == (1, [])
    assert place.mine()[0]["latest"]["left_at"] is None

    place.town.clock.advance(timedelta(minutes=5))
    assert ok(place.leaves(waiting["id"])).json()["left_at"]
    # A second tap changes nothing.
    assert ok(place.leaves(waiting["id"])).json()["left_at"]
    assert place.inbox(place.bimal) == []
    (gone,) = place.helpers()["others"]
    assert gone["left_at"] is not None
    (day,) = place.month(link)["days"]
    assert (day["day"], len(day["stays"])) == ("2027-01-15", 1)


def test_a_second_tap_is_not_a_second_visit(place: Help) -> None:
    link = ok(place.add()).json()
    one = place.id_of(link)
    first = ok(place.comes(one, key="one-tap-0001")).json()
    assert ok(place.comes(one)).json()["entered_at"] == first["entered_at"]
    ok(place.leaves(one))
    # The first tap arrives again after they have left.
    ok(place.comes(one, key="one-tap-0001"))
    assert place.helpers()["inside"] == []
    # Coming back on the same day is a second stay.
    ok(place.comes(one))
    assert [len(day["stays"]) for day in place.month(link)["days"]] == [2]


def test_an_exit_that_nobody_wrote_down_gets_no_invented_time(place: Help) -> None:
    link = ok(place.add()).json()
    one = place.id_of(link)
    ok(place.comes(one))
    place.later(days=1)
    ok(place.comes(one))
    first, second = place.month(link)["days"]
    assert first["stays"][0]["exit_missed"] is True
    assert first["stays"][0]["left_at"] is None
    assert second["stays"][0]["exit_missed"] is False
    ok(place.leaves(one, seen=False))
    assert place.helpers()["inside"] == []
    assert place.month(link)["days"][1]["stays"][0]["exit_missed"] is True
    place.later(hours=13)
    refused(place.leaves(one), 409, "visitors.not_now")


def test_nobody_is_let_in_without_a_flat(place: Help) -> None:
    link = ok(place.add()).json()
    one = place.id_of(link)
    ok(place.comes(one))
    ok(place.post(f"/helper-links/{link['id']}/end", who=place.bimal))
    # They are still inside, so the guard can still let them out.
    assert [found["id"] for found in place.helpers()["inside"]] == [one]
    ok(place.leaves(one))
    assert place.helpers()["others"] == []
    refused(place.comes(one), 409, "visitors.helper_not_expected")


def test_a_guard_finds_helpers_by_name_number_and_flat(place: Help) -> None:
    ok(place.add())
    ramesh = ok(place.add("Ramesh", "driver")).json()
    place.move_in(place.flat("B-7"), place.party("Old Tenant"))
    for search in ("rame", ramesh["number"]):
        assert [one["name"] for one in place.helpers(search)["others"]] == ["Ramesh"]
    assert [one["name"] for one in place.helpers("A-101")["others"]] == ["Ramesh", "Sunita"]
    assert place.helpers("B-7") | {"now": ""} == {
        "now": "",
        "inside": [],
        "others": [],
        "more": False,
    }
    # A percent sign is a letter like any other.
    assert place.helpers("%25")["others"] == []


def test_a_guard_sees_only_what_the_gate_needs(place: Help) -> None:
    """RBAC_SECURITY.md section 6. A new field here is a decision and not an accident."""
    link = ok(place.add()).json()
    (one,) = place.helpers()["others"]
    assert set(one) == {"id", "number", "name", "kind", "flats", "entered_at", "left_at"}
    for path in ("/helpers", f"/helpers/{one['id']}/stays"):
        refused(place.guard.inside(place.society, "GET", path), 403, "access.denied")
    assert place.get("/my-helpers", place.guard) == {"homes": [], "helpers": []}
    path = f"/helper-links/{link['id']}/attendance?month=2027-01"
    refused(place.guard.inside(place.society, "GET", path), 403, "access.denied")


# Several flats


def test_two_flats_share_a_helper_and_do_not_learn_of_each_other(place: Help) -> None:
    first = ok(place.add()).json()
    one = place.id_of(first)
    ok(place.comes(one))
    ok(place.leaves(one))
    place.town.clock.advance(timedelta(minutes=5))
    home, eva = place.second_home()
    found = ok(place.post("/helper-checks", {"number": first["number"]}, eva)).json()
    assert found == {"name": "Sunita", "kind": "maid"}
    second = ok(place.join(home, first["number"], eva)).json()
    # What was before is not theirs to see.
    assert second["latest"] is None
    assert place.month(second, who=eva)["days"] == []
    refused(place.join(home, first["number"], eva), 409, "visitors.helper_known")
    assert place.helpers()["others"][0]["flats"] == ["A-101", "A-102"]

    ok(place.comes(one))
    assert len(place.inbox(place.bimal)) == len(place.inbox(eva)) == 1
    for who, link, days in ((place.bimal, first, 2), (eva, second, 1)):
        assert [len(day["stays"]) for day in place.month(link, who=who)["days"]] == [days]
        assert "A-102" not in str(place.mine(place.bimal))
    # One flat stops, and the other goes on.
    ok(place.leaves(one))
    place.town.clock.advance(timedelta(minutes=1))
    ok(place.post(f"/helper-links/{first['id']}/end", who=place.bimal))
    ok(place.comes(one))
    assert place.inbox(place.bimal) == []
    ended = place.mine()[0]
    assert (ended["status"], ended["latest"]["left_at"] is not None) == ("ended", True)
    path = f"/helper-links/{second['id']}/attendance?month=2027-01"
    refused(place.bimal.inside(place.society, "GET", path), 403, "access.denied")
    refused(place.post(f"/helper-links/{second['id']}/end", who=place.bimal), 403, "access.denied")


def test_a_household_chooses_whether_it_is_told(place: Help) -> None:
    link = ok(place.add()).json()
    path = f"/helper-links/{link['id']}/messages"
    ok(place.bimal.inside(place.society, "PUT", path, {"tell": False}))
    ok(place.comes(place.id_of(link)))
    assert place.inbox(place.bimal) == []
    assert place.mine()[0]["latest"] is not None


def test_a_home_has_limits(place: Help) -> None:
    ok(place.add())
    refused(place.add("sunita"), 409, "visitors.helper_known")
    ok(place.add("Sunita", "cook"))
    for count in range(18):
        ok(place.add(f"Helper {count}"))
    refused(place.add("One more"), 409, "visitors.too_many_helpers")
    refused(
        place.post("/helper-checks", {"number": "00000"}, place.bimal), 404, "resource.not_found"
    )


def test_family_looks_after_the_help_and_an_owner_elsewhere_does_not(place: Help) -> None:
    party, fay = place.with_login("Fay", FAY)
    body = {"party_id": party["id"], "relationship": "spouse"}
    ok(place.post(f"/occupancies/{place.home}/occupants", body))
    link = ok(place.add(by=fay)).json()
    assert place.mine()[0]["id"] == link["id"]
    owner_party, owner = place.with_login("Eva", EVA)
    ok(place.own(place.unit, owner_party))
    assert place.get("/my-helpers", owner) == {"homes": [], "helpers": []}
    refused(place.add("Ramesh", by=owner), 403, "access.denied")


def test_whoever_moves_out_takes_their_help_along(place: Help) -> None:
    link = ok(place.add()).json()
    one = place.id_of(link)
    ok(place.comes(one))
    ok(place.leaves(one))
    ok(place.post(f"/occupancies/{place.home}/end", {"on": "2027-01-15", "reason": "Lease over"}))
    party, eva = place.with_login("Eva", EVA)
    place.move_in(place.unit, party, since="2027-01-15")
    refused(place.comes(one), 409, "visitors.helper_not_expected")
    board = place.helpers()
    assert (board["inside"], board["others"]) == ([], [])
    path = f"/helper-links/{link['id']}/attendance?month=2027-01"
    for who in (eva, place.bimal):
        assert place.mine(who) == []
        refused(who.inside(place.society, "GET", path), 403, "access.denied")


# The office


def write_down(place: Help, name: str = "Sunita", kind: str = "maid") -> Any:
    return ok(place.post("/helpers", {"name": name, "kind": kind})).json()


def test_a_flat_with_the_app_answers_for_itself(place: Help) -> None:
    helper = write_down(place)
    asked = ok(place.post(f"/helpers/{helper['id']}/flats", {"unit_id": place.unit})).json()
    assert [flat["status"] for flat in asked["flats"]] == ["proposed"]
    # Until then the word of the office opens nothing.
    refused(place.comes(helper["id"]), 409, "visitors.helper_not_expected")
    title = "Does Sunita work for you?"
    assert [one[0] for one in place.inbox(place.bimal)] == [title]
    (link,) = place.mine()
    answer = f"/helper-links/{link['id']}/answer"
    refused(place.post(answer, {"works_here": True}), 403, "access.denied")
    ok(place.post(answer, {"works_here": True}, place.bimal))
    refused(place.post(answer, {"works_here": False}, place.bimal), 409, "visitors.not_now")
    assert place.inbox(place.bimal) == []
    ok(place.comes(helper["id"]))


def test_a_flat_can_say_no_or_join_before_it_answers(place: Help) -> None:
    helper = write_down(place)
    flats = f"/helpers/{helper['id']}/flats"
    ok(place.post(flats, {"unit_id": place.unit}))
    (link,) = place.mine()
    ok(place.post(f"/helper-links/{link['id']}/answer", {"works_here": False}, place.bimal))
    assert place.mine() == []
    ok(place.post(flats, {"unit_id": place.unit}))
    joined = ok(place.join(place.home, helper["number"], place.bimal)).json()
    assert joined["status"] == "active"
    assert len(place.mine()) == 1


def test_the_office_speaks_for_a_flat_without_the_app(place: Help) -> None:
    helper = write_down(place)
    unit = place.flat("A-103")
    flats = f"/helpers/{helper['id']}/flats"
    empty = refused(place.post(flats, {"unit_id": unit}), 422, "request.invalid")
    assert empty["errors"][0]["code"] == "nobody_lives_there"
    place.move_in(unit, place.party("Old Tenant"))
    added = ok(place.post(flats, {"unit_id": unit})).json()
    assert [flat["status"] for flat in added["flats"]] == ["active"]
    ok(place.comes(helper["id"]))
    ok(place.leaves(helper["id"]))
    remove = f"/helper-flats/{added['flats'][0]['id']}/remove"
    assert ok(place.post(remove)).json()["flats"] == []
    refused(place.post(remove), 409, "visitors.not_now")


def test_the_office_picks_the_household_where_there_are_two(place: Help) -> None:
    helper, unit = write_down(place), place.flat("A-104")
    (one, _), (two, devan) = place.with_login("Eva", EVA), place.with_login("Devan", DEVAN)
    place.move_in(unit, one)
    body = {"kind": "let", "primary_party_id": two["id"], "since": "2026-01-01", "household": 2}
    homes = ok(place.post(f"/units/{unit}/occupancies", body)).json()["occupancies"]
    flats = f"/helpers/{helper['id']}/flats"
    unclear = refused(place.post(flats, {"unit_id": unit}), 422, "request.invalid")
    assert unclear["errors"][0]["code"] == "choose_household"
    (second,) = (home["id"] for home in homes if home["household"] == 2)
    ok(place.post(flats, {"unit_id": unit, "occupancy_id": second}))
    assert len(place.mine(devan)) == 1


def test_whom_the_office_takes_off_the_list_stays_out(place: Help) -> None:
    link = ok(place.add()).json()
    one = place.id_of(link)
    ended = ok(place.post(f"/helpers/{one}/end", {"reason": "Decided by the committee"})).json()
    assert (ended["flats"], ended["ended_reason"]) == ([], "Decided by the committee")
    (told,) = place.inbox(place.bimal)
    assert told[0] == "Sunita is no longer let in"
    assert "committee" not in told[1]
    refused(place.comes(one), 409, "visitors.helper_not_expected")
    refused(place.join(place.home, link["number"], place.bimal), 409, "visitors.helper_ended")
    change = {"version": ended["version"], "name": "Sunita", "kind": "cook"}
    path = f"/helpers/{one}"
    refused(place.admin.inside(place.society, "PUT", path, change), 409, "visitors.helper_ended")
    assert place.get("/helpers")["items"] == []
    assert len(place.get("/helpers?show=ended")["items"]) == 1
    assert "visitors.helper.ended" in place.town.audited(place.society)


def test_the_office_keeps_the_list_and_looks_attendance_up(place: Help) -> None:
    helper = write_down(place, "Zarina")
    path = f"/helpers/{helper['id']}"
    corrected = {"version": 1, "name": "Zareena", "kind": "cook"}
    assert ok(place.admin.inside(place.society, "PUT", path, corrected)).json()["name"] == "Zareena"
    refused(place.admin.inside(place.society, "PUT", path, corrected), 409, "resource.changed")
    link = ok(place.add()).json()
    one = place.id_of(link)
    ok(place.comes(one))
    page = place.get("/helpers?limit=1")
    assert [found["name"] for found in page["items"]] == ["Sunita"]
    rest = place.get(f"/helpers?limit=1&cursor={page['next_cursor']}")
    assert [found["name"] for found in rest["items"]] == ["Zareena"]
    (inside,) = place.get("/helpers?show=inside")["items"]
    assert (inside["id"], inside["added_by"] is not None) == (one, True)
    assert len(place.get("/helpers?q=A-101")["items"]) == 1

    ok(place.leaves(one))
    ok(place.comes(one))
    latest = place.get(f"/helpers/{one}/stays?limit=1")
    assert latest["items"][0]["left_at"] is None
    assert len(place.get(f"/helpers/{one}/stays?cursor={latest['next_cursor']}")["items"]) == 1
    assert place.town.audited(place.society).count("visitors.helper.attendance_read") == 1
    refused(place.bimal.inside(place.society, "GET", "/helpers"), 403, "access.denied")
    refused(place.comes(str(uuid.uuid7())), 404, "resource.not_found")
