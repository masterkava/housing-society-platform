"""Complaints: who raises, sees and works on them, and what happens when time passes."""

import uuid
from datetime import timedelta
from typing import Any

import pytest

from app.modules.complaints.domain.complaints import USUAL, Category
from tests.files import PDF, PNG, send_file
from tests.test_property import Office
from tests.test_society import add_node, add_units
from tests.town import ASHA, BIMAL, CHITRA, DEVAN, WHY, Resident, Town, ok, refused

EVA, FINN, GITA, HARI = (f"900000000{n}" for n in range(6, 10))
NOBODY = str(uuid.UUID(int=0))


class Desk(Office):
    """A flat that is let: Bimal owns it, Devan rents it and lives there with Eva. Finn repairs."""

    def __init__(self, town: Town) -> None:
        super().__init__(town)
        self.tower = str(ok(add_node(self.admin, self.society, "tower", "A")).json()["id"])
        flats = ok(add_units(self.admin, self.society, "A-101", "A-102", node=self.tower)).json()
        self.unit, self.next_door = (str(one["id"]) for one in flats["items"])
        owner, self.owner = self.with_login("Bimal", BIMAL)
        tenant, self.tenant = self.with_login("Devan", DEVAN)
        wife, self.wife = self.with_login("Eva", EVA)
        ok(self.own(self.unit, owner))
        others = [{"party_id": wife["id"], "relationship": "spouse"}]
        self.home = self.move_in(self.unit, tenant, others=others)
        self.staff = town.person(FINN, self.society, "society_staff")

    def send(self, path: str, body: Any, who: Resident, key: str | None = None) -> Any:
        return who.client.post(
            f"/api/v1/societies/{self.society}{path}",
            json=body,
            headers={
                "Authorization": f"Bearer {who.token}",
                "Idempotency-Key": key or uuid.uuid4().hex,
            },
        )

    def try_to_raise(self, who: Resident, key: str | None = None, **extra: Any) -> Any:
        body = {"title": "The tap drips", "category": "plumbing", "place": "home", **extra}
        return self.send("/my-complaints", {"unit_id": self.unit, **body}, who, key)

    def raised(self, who: Resident | None = None, **extra: Any) -> Any:
        return ok(self.try_to_raise(who or self.tenant, **extra)).json()

    def try_to_record(self, who: Resident | None = None, **extra: Any) -> Any:
        body = {"title": "A lamp is broken", "category": "electrical", "place": "society", **extra}
        return self.send("/complaints", body, who or self.admin)

    def recorded(self, **extra: Any) -> Any:
        return ok(self.try_to_record(**extra)).json()

    def step(self, complaint: Any, what: str, who: Resident | None = None, **body: Any) -> Any:
        return self.post(f"/complaints/{complaint['id']}/{what}", body, who)

    def assign(self, complaint: Any, to: Resident | None = None, **extra: Any) -> Any:
        user = str((to or self.staff).user_id)
        return ok(self.step(complaint, "assign", assignee_id=user, **extra)).json()

    def resolved(self, who: Resident | None = None, **extra: Any) -> Any:
        complaint = self.raised(who, **extra)
        self.assign(complaint)
        return ok(self.step(complaint, "resolve", self.staff, note="New washer")).json()

    def seen(self, complaint: Any, who: Resident) -> Any:
        return self.get(f"/complaints/{complaint['id']}", who)

    def hidden(self, complaint: Any, who: Resident) -> None:
        response = who.inside(self.society, "GET", f"/complaints/{complaint['id']}")
        refused(response, 404, "resource.not_found")

    def listed(self, who: Resident, path: str = "/my-complaints") -> list[str]:
        return [one["title"] for one in self.get(path, who)["items"]]

    def told(self, who: Resident) -> list[str]:
        """The newest first."""
        return [
            one["title"] for one in self.get("/my-notifications", who)["items"] if one["source_id"]
        ]

    def photo(self, who: Resident, content: bytes = PNG, name: str = "tap.png") -> Any:
        base = f"/api/v1/societies/{self.society}"
        headers = {"Authorization": f"Bearer {who.token}"}
        return send_file(who.client, base, content, name, headers=headers)

    def later(self, *others: tuple[Resident, str], **time: float) -> None:
        """The workers do what is due by then, and everybody signs in again."""
        self.town.clock.advance(timedelta(**time))
        self.town.run_workers()
        known = [
            (self.admin, ASHA),
            (self.secretary, CHITRA),
            (self.owner, BIMAL),
            (self.tenant, DEVAN),
            (self.wife, EVA),
            (self.staff, FINN),
        ]
        for person, phone in [*known, *others]:
            person.token = self.town.person(phone).token


@pytest.fixture
def desk(town: Town) -> Desk:
    return Desk(town)


def field_code(response: Any) -> tuple[str, str]:
    (error,) = refused(response, 422, "request.invalid")["errors"]
    return error["field"], error["code"]


def kinds(complaint: Any) -> list[str]:
    return [one["kind"] for one in complaint["timeline"]]


# From beginning to end


def test_a_complaint_from_the_first_word_to_the_last(desk: Desk) -> None:
    complaint = desk.raised(details="In the kitchen", location="Kitchen")
    assert (complaint["reference"], complaint["status"]) == ("C-2027-0001", "open")
    assert (complaint["unit_label"], complaint["building"]) == ("A-101", "A")
    assert complaint["may"] == ["comment", "withdraw", "share"]
    assert desk.told(desk.admin) == desk.told(desk.secretary) == ["New complaint C-2027-0001"]
    assert desk.told(desk.tenant) == []

    given = desk.assign(complaint, helper="Raju the plumber", note="Before noon, please")
    assert (given["status"], given["helper"]) == ("assigned", "Raju the plumber")
    assert desk.told(desk.staff) == ["C-2027-0001 was given to you"]
    assert desk.told(desk.tenant) == ["C-2027-0001: somebody looks after it"]
    assert desk.listed(desk.staff, "/my-complaint-work") == ["The tap drips"]
    seen = desk.seen(complaint, desk.staff)
    assert seen["may"] == ["comment", "note", "start", "hold", "resolve"]

    assert ok(desk.step(complaint, "start", desk.staff)).json()["status"] == "in_progress"
    done = ok(desk.step(complaint, "resolve", desk.staff, note="New washer")).json()
    assert done["status"] == "resolved"
    assert desk.listed(desk.staff, "/my-complaint-work") == []
    mine = desk.seen(complaint, desk.tenant)
    assert mine["may"] == ["comment", "confirm", "reopen"]

    end = ok(desk.step(complaint, "confirm", desk.tenant, rating=4, note="Thank you")).json()
    assert (end["status"], end["outcome"], end["rating"]) == ("closed", "done", 4)
    assert kinds(end) == ["raised", "assigned", "started", "resolved", "confirmed"]
    assert [one["by_me"] for one in end["timeline"]] == [True, False, False, False, True]
    refused(desk.step(complaint, "confirm", desk.tenant, rating=1), 409, "complaints.not_now")
    refused(desk.step(complaint, "start", desk.staff), 409, "complaints.not_now")
    audited = [one for one in desk.town.audited(desk.society) if one.startswith("complaints.")]
    assert audited == [
        f"complaints.complaint.{kind}"
        for kind in ("raised", "assigned", "started", "resolved", "confirmed")
    ]


def test_numbers_count_up_and_a_repeat_adds_nothing(desk: Desk) -> None:
    first = ok(desk.try_to_raise(desk.tenant, "key-00000001")).json()
    again = ok(desk.try_to_raise(desk.tenant, "key-00000001")).json()
    assert first["id"] == again["id"]
    assert desk.raised()["reference"] == "C-2027-0002"
    recorded = desk.recorded()
    assert recorded["reference"] == "C-2027-0003"
    # The year is that of India, where it begins earlier.
    for _ in range(7):
        desk.later(days=50)
    desk.later(hours=8, minutes=30)
    assert desk.raised()["reference"] == "C-2028-0001"


def test_one_person_cannot_flood_the_office(desk: Desk) -> None:
    for number in range(20):
        desk.raised(title=f"Number {number}")
    refused(desk.try_to_raise(desk.tenant), 429, "request.too_many")
    desk.raised(desk.wife)


# Who sees what


def test_a_home_shares_what_is_wrong_at_home(desk: Desk) -> None:
    tap = desk.raised()
    stairs = desk.raised(title="Dark stairs", place="building", category="electrical")
    assert desk.listed(desk.wife) == ["The tap drips"]
    assert desk.listed(desk.tenant) == ["Dark stairs", "The tap drips"]
    ok(desk.step(tap, "comments", desk.wife, text="It got worse"))
    desk.hidden(stairs, desk.wife)
    # The owner hears nothing of it, and staff only when it is given to them.
    for who in (desk.owner, desk.staff):
        assert desk.listed(who) == []
        desk.hidden(tap, who)
        refused(desk.step(tap, "comments", who, text="Hello"), 404, "resource.not_found")
    refused(desk.step(tap, "resolve", desk.staff, note="Done"), 404, "resource.not_found")
    refused(desk.step(tap, "assign", desk.tenant, assignee_id=NOBODY), 403, "access.denied")
    refused(desk.step(tap, "resolve", desk.tenant, note="Done"), 403, "access.denied")
    refused(desk.step(tap, "notes", desk.tenant, text="Mine"), 403, "access.denied")
    refused(desk.staff.inside(desk.society, "GET", "/complaints"), 403, "access.denied")


def test_a_tenant_decides_whether_the_owner_sees_it(desk: Desk) -> None:
    tap = desk.raised()
    refused(desk.step(tap, "share", desk.wife), 403, "access.denied")
    shared = ok(desk.step(tap, "share", desk.tenant)).json()
    assert shared["shared_with_owner"]
    assert "share" not in shared["may"]
    assert desk.told(desk.owner) == ["A complaint about your flat"]
    assert desk.listed(desk.owner) == ["The tap drips"]
    assert desk.seen(tap, desk.owner)["may"] == []
    refused(desk.step(tap, "comments", desk.owner, text="Hello"), 403, "access.denied")
    refused(desk.step(tap, "withdraw", desk.owner), 403, "access.denied")
    # The stairs are no matter between these two.
    stairs = desk.raised(place="building")
    assert "share" not in stairs["may"]
    refused(desk.step(stairs, "share", desk.tenant), 403, "access.denied")


def test_an_owner_complains_about_a_flat_that_is_let(desk: Desk) -> None:
    damp = desk.raised(desk.owner, title="Damp wall")
    assert not damp["shared_with_owner"]
    assert damp["may"] == ["comment", "withdraw"]
    desk.hidden(damp, desk.tenant)
    assert desk.told(desk.tenant) == []
    refused(desk.try_to_raise(desk.owner, unit_id=desk.next_door), 404, "resource.not_found")
    refused(desk.try_to_raise(desk.staff), 404, "resource.not_found")
    refused(desk.try_to_raise(desk.tenant, unit_id=NOBODY), 404, "resource.not_found")


def test_who_moved_out_still_reads_and_does_nothing(desk: Desk) -> None:
    tap = desk.raised()
    body = {"on": "2027-01-10", **WHY}
    ok(desk.post(f"/occupancies/{desk.home}/end", body))
    seen = desk.seen(tap, desk.tenant)
    assert seen["may"] == []
    refused(desk.step(tap, "withdraw", desk.tenant), 403, "access.denied")
    refused(desk.try_to_raise(desk.tenant), 404, "resource.not_found")
    desk.hidden(tap, desk.wife)
    # Whoever comes next learns nothing about those before.
    gita, person = desk.with_login("Gita", GITA)
    desk.move_in(desk.unit, gita, since="2027-01-11")
    assert desk.listed(person) == []
    desk.hidden(tap, person)


def test_notes_of_the_office_stay_inside(desk: Desk) -> None:
    tap = desk.raised()
    desk.assign(tap)
    before = desk.told(desk.tenant)
    ok(desk.step(tap, "notes", text="The third time this year", photos=[desk.photo(desk.admin)]))
    ok(desk.step(tap, "comments", desk.staff, text="Tomorrow at ten?"))
    assert len(desk.told(desk.tenant)) == len(before) + 1
    assert desk.told(desk.staff)[0] == "New message about C-2027-0001"
    assert [one["note"] for one in desk.seen(tap, desk.staff)["timeline"][-2:]] == [
        "The third time this year",
        "Tomorrow at ten?",
    ]
    mine = desk.seen(tap, desk.tenant)
    assert "third time" not in str(mine)
    assert ok(desk.step(tap, "photo-links", desk.tenant)).json()["items"] == []
    assert len(ok(desk.step(tap, "photo-links", desk.staff)).json()["items"]) == 1


def test_work_goes_with_the_role(desk: Desk) -> None:
    tap = desk.raised()
    desk.assign(tap)
    assert desk.seen(tap, desk.staff)["may"]
    roles = desk.get("/role-assignments")["items"]
    (role,) = [one for one in roles if one["role"] == "society_staff"]
    ok(desk.post(f"/role-assignments/{role['id']}/end", WHY))
    desk.hidden(tap, desk.staff)
    assert desk.listed(desk.staff, "/my-complaint-work") == []
    refused(desk.step(tap, "resolve", desk.staff, note="Done"), 403, "access.denied")
    code = desk.step(tap, "assign", assignee_id=str(desk.staff.user_id))
    assert field_code(code) == ("body.assignee_id", "cannot_be_given")
    assert [one["name"] for one in desk.get("/complaint-assignees")["items"]] == ["Somebody"] * 2


def test_a_manager_of_one_building_works_in_that_building(desk: Desk) -> None:
    other = str(ok(add_node(desk.admin, desk.society, "tower", "B")).json()["id"])
    manager = desk.town.person(HARI, desk.society)
    proposal = desk.admin.propose(desk.society, manager, "facility_manager", node_id=desk.tower)
    ok(desk.secretary.decide(desk.society, proposal, "approve"))
    able = desk.get("/capabilities", manager)
    assert "complaints.complaint.manage" in able["in_buildings"]
    assert "complaints.complaint.manage" not in able["permissions"]

    tap = desk.raised()
    far = desk.recorded(title="Broken door", place="building", node_id=other)
    gate = desk.recorded(title="The gate squeaks")
    assert desk.told(manager) == ["New complaint C-2027-0001"]
    assert desk.listed(manager, "/complaints") == ["The tap drips"]
    counts = desk.get("/complaint-counts", manager)
    assert (counts["active"], counts["waiting"]) == (1, 1)
    assert counts["by_category"] == [{"category": "plumbing", "count": 1}]
    for one in (far, gate):
        desk.hidden(one, manager)
        body = {"assignee_id": str(manager.user_id)}
        refused(desk.step(one, "assign", manager, **body), 403, "access.denied")
    ok(desk.step(tap, "assign", manager, assignee_id=str(manager.user_id)))
    assert desk.listed(manager, "/my-complaint-work") == ["The tap drips"]
    ok(desk.step(tap, "resolve", manager, note="Done"))
    ok(desk.try_to_record(manager, place="building", node_id=desk.tower))
    refused(desk.try_to_record(manager, place="building", node_id=other), 403, "access.denied")
    refused(desk.try_to_record(manager), 403, "access.denied")
    people = desk.get(f"/complaint-assignees?node_id={desk.tower}", manager)["items"]
    assert str(manager.user_id) in {one["user_id"] for one in people}
    assert str(manager.user_id) not in {
        one["user_id"] for one in desk.get(f"/complaint-assignees?node_id={other}")["items"]
    }


# The office writes it down


def test_the_office_records_for_the_people_of_a_flat(desk: Desk) -> None:
    called = desk.recorded(title="No light", place="home", unit_id=desk.unit)
    assert called["by_office"]
    for who in (desk.tenant, desk.wife):
        assert desk.told(who) == ["The office wrote down your complaint"]
        assert desk.listed(who) == ["No light"]
    assert desk.listed(desk.owner) == []
    ok(desk.step(called, "resolve", note="New bulb"))
    ok(desk.step(called, "confirm", desk.wife, rating=5))
    flat_needed = desk.try_to_record(place="home")
    assert field_code(flat_needed) == ("body.unit_id", "flat_needed")
    assert field_code(desk.try_to_record(place="building")) == ("body.place", "no_building")
    refused(desk.try_to_record(place="building", node_id=NOBODY), 404, "resource.not_found")
    refused(desk.try_to_record(desk.tenant), 403, "access.denied")


def test_an_empty_flat_belongs_to_its_owner(desk: Desk) -> None:
    gita, person = desk.with_login("Gita", GITA)
    ok(desk.own(desk.next_door, gita))
    leak = desk.recorded(title="Water comes out", place="home", unit_id=desk.next_door)
    assert desk.told(person) == ["The office wrote down your complaint"]
    assert "withdraw" in desk.seen(leak, person)["may"]


# Time


def test_a_late_complaint_is_brought_to_the_committee_once(desk: Desk) -> None:
    chairman = desk.town.person(GITA, desk.society, "chairman")
    tap = desk.raised()
    desk.assign(tap)
    desk.later(hours=47)
    assert desk.seen(tap, desk.tenant)["escalated_at"] is None
    desk.later((chairman, GITA), hours=1, minutes=1)
    seen = desk.seen(tap, desk.tenant)
    assert (seen["late"], kinds(seen)[-1]) == (True, "escalated")
    assert seen["timeline"][-1]["by"] is None
    for who in (chairman, desk.admin, desk.secretary, desk.staff):
        assert desk.told(who)[0] == "C-2027-0001 is late"
    assert "C-2027-0001 is late" not in desk.told(desk.tenant)
    assert desk.listed(chairman, "/complaints?late=true") == ["The tap drips"]
    assert desk.get("/complaint-counts")["late"] == 1
    refused(desk.step(tap, "resolve", chairman, note="Done"), 403, "access.denied")


def test_nobody_is_told_about_what_was_done_in_time(desk: Desk) -> None:
    desk.resolved()
    held = desk.raised(title="Slow lift", category="lift", place="building")
    refused_start = desk.step(held, "start")
    refused(refused_start, 409, "complaints.not_now")
    ok(desk.step(held, "hold", reason="The part is ordered", until="2027-01-20"))
    assert desk.told(desk.tenant)[0] == "C-2027-0002 has to wait"
    desk.later(days=3)
    assert desk.get("/complaint-counts")["late"] == 0
    assert "escalated" not in kinds(desk.seen(held, desk.tenant))
    # The wait lasts to the end of that day in India.
    desk.later(days=2, hours=9)
    assert kinds(desk.seen(held, desk.tenant))[-1] == "escalated"


def test_a_wait_has_a_sensible_end(desk: Desk) -> None:
    tap = desk.raised()
    for until, code in (("2027-01-14", "in_the_past"), ("2027-12-01", "too_far")):
        response = desk.step(tap, "hold", reason="Later", until=until)
        assert field_code(response) == ("body.until", code)
    due = tap["due_at"]
    # A short wait does not take away time.
    held = ok(desk.step(tap, "hold", reason="Later", until="2027-01-15")).json()
    assert held["due_at"] == due


def test_the_time_follows_the_heading(desk: Desk) -> None:
    tap = desk.raised()
    path = f"/complaints/{tap['id']}"
    body = {"version": tap["version"], "category": "water", "priority": "urgent"}
    changed = ok(desk.admin.inside(desk.society, "PUT", path, body)).json()
    assert (changed["category"], changed["priority"]) == ("water", "urgent")
    assert kinds(changed) == ["raised", "changed"]
    refused(desk.admin.inside(desk.society, "PUT", path, body), 409, "resource.changed")
    desk.later(hours=6, minutes=1)
    assert desk.seen(tap, desk.tenant)["escalated_at"]
    # The first deadline comes too, and says nothing new.
    desk.later(hours=48)
    assert kinds(desk.seen(tap, desk.tenant)).count("escalated") == 1


def test_silence_closes_and_an_objection_opens_again(desk: Desk) -> None:
    tap = desk.resolved()
    desk.later(days=7, minutes=1)
    seen = desk.seen(tap, desk.tenant)
    assert (seen["status"], seen["outcome"], kinds(seen)[-1]) == ("closed", "done", "lapsed")
    assert seen["may"] == ["confirm", "reopen"]
    again = ok(desk.step(tap, "reopen", desk.tenant, reason="It drips again")).json()
    assert (again["status"], again["outcome"], again["rating"]) == ("reopened", None, None)
    assert not again["late"]
    assert desk.told(desk.staff)[0] == desk.told(desk.admin)[0] == "C-2027-0001 was opened again"
    ok(desk.step(tap, "start", desk.staff))
    # A second time it is late is told again.
    desk.later(hours=48, minutes=1)
    assert kinds(desk.seen(tap, desk.tenant))[-1] == "escalated"


def test_after_two_weeks_it_is_a_new_complaint(desk: Desk) -> None:
    tap = desk.resolved()
    desk.later(days=14)
    refused(desk.step(tap, "reopen", desk.tenant, reason="Again"), 409, "complaints.too_late")
    refused(desk.step(tap, "reopen", reason="Again"), 409, "complaints.too_late")
    # How it went can still be said.
    rated = ok(desk.step(tap, "confirm", desk.tenant, rating=2)).json()
    assert (rated["rating"], rated["may"]) == (2, [])


def test_the_office_closes_with_a_reason(desk: Desk) -> None:
    noise = desk.raised(title="Loud music", category="neighbours")
    refused(desk.step(noise, "close", desk.tenant, reason="No, thanks"), 403, "access.denied")
    closed = ok(desk.step(noise, "close", reason="Please call the police")).json()
    assert closed["outcome"] == "declined"
    assert desk.told(desk.tenant) == ["C-2027-0001 was closed"]
    mine = desk.seen(noise, desk.tenant)
    # Nothing was done, so there is nothing to rate.
    assert mine["may"] == ["reopen"]
    refused(desk.step(noise, "confirm", desk.tenant, rating=1), 409, "complaints.not_now")
    done = desk.resolved()
    assert ok(desk.step(done, "close", reason="They said so by phone")).json()["outcome"] == "done"


def test_whoever_raised_it_takes_it_back(desk: Desk) -> None:
    tap = desk.raised()
    desk.assign(tap)
    gone = ok(desk.step(tap, "withdraw", desk.tenant)).json()
    assert (gone["status"], gone["outcome"]) == ("closed", "withdrawn")
    assert desk.told(desk.staff)[0] == "C-2027-0001 was withdrawn"
    refused(desk.step(tap, "resolve", desk.staff, note="Done"), 409, "complaints.not_now")
    desk.later(days=3)
    assert "C-2027-0001 is late" not in desk.told(desk.admin)


# Photos


def test_photos_open_for_whoever_sees_the_complaint(desk: Desk) -> None:
    tap = desk.raised(photos=[desk.photo(desk.tenant)])
    (photo,) = tap["timeline"][0]["photos"]
    links = ok(desk.step(tap, "photo-links", desk.wife)).json()["items"]
    assert [one["id"] for one in links] == [photo["id"]]
    opened = desk.tenant.client.get(links[0]["url"])
    assert (opened.status_code, opened.content) == (200, PNG)
    refused(desk.step(tap, "photo-links", desk.owner), 404, "resource.not_found")

    used = desk.photo(desk.tenant)
    desk.raised(photos=[used])
    refused_twice = desk.try_to_raise(desk.tenant, photos=[used])
    assert refused_twice.status_code in (404, 409, 422)
    paper = desk.photo(desk.tenant, PDF, "paper.pdf")
    assert field_code(desk.try_to_raise(desk.tenant, photos=[paper])) == (
        "body.photos",
        "not_a_photo",
    )
    # A photo that somebody else sent is not theirs to use.
    assert not desk.try_to_raise(desk.tenant, photos=[desk.photo(desk.wife)]).is_success
    same = desk.photo(desk.tenant)
    double = desk.try_to_raise(desk.tenant, photos=[same, same])
    assert field_code(double) == ("body.photos", "too_many_photos")
    # What was refused left no number behind.
    assert desk.raised()["reference"] == "C-2027-0003"


# Finding them, and the rules


def test_the_office_finds_what_has_to_be_done(desk: Desk) -> None:
    desk.raised()
    lift = desk.raised(title="Lift stuck", category="lift", place="building", priority="urgent")
    desk.raised(desk.owner, title="Damp wall", category="building")
    desk.resolved(title="Old tap")
    # By the time they are due.
    assert desk.listed(desk.admin, "/complaints") == ["Lift stuck", "The tap drips", "Damp wall"]
    first = desk.get("/complaints?limit=2")
    assert len(first["items"]) == 2
    assert desk.listed(desk.admin, f"/complaints?limit=2&cursor={first['next_cursor']}") == [
        "Damp wall"
    ]
    assert field_code(desk.admin.inside(desk.society, "GET", "/complaints?cursor=x"))
    desk.assign(lift, desk.admin)
    for query, titles in {
        "category=lift": ["Lift stuck"],
        "waiting=true": ["The tap drips", "Damp wall"],
        "mine=true": ["Lift stuck"],
        "show=resolved": ["Old tap"],
        "show=closed": [],
        "q=damp": ["Damp wall"],
        "q=C-2027-0002": ["Lift stuck"],
        "q=2": ["Lift stuck"],
        "q=c-2026-2": [],
        "q=99999999999999": [],
        f"unit_id={desk.next_door}": [],
    }.items():
        assert desk.listed(desk.admin, f"/complaints?{query}") == titles, query
    counts = desk.get("/complaint-counts")
    assert {name: counts[name] for name in ("active", "waiting", "to_confirm", "mine")} == {
        "active": 3,
        "waiting": 2,
        "to_confirm": 1,
        "mine": 1,
    }
    page = desk.get("/my-complaints?limit=2", desk.tenant)
    rest = desk.get(f"/my-complaints?limit=2&cursor={page['next_cursor']}", desk.tenant)
    assert [one["title"] for one in page["items"] + rest["items"]] == [
        "Old tap",
        "Lift stuck",
        "The tap drips",
    ]


def test_opening_it_takes_the_mark_away(desk: Desk) -> None:
    tap = desk.raised()
    assert desk.get("/complaints")["items"][0]["unread"]
    desk.seen(tap, desk.admin)
    assert not desk.get("/complaints")["items"][0]["unread"]


def rule(desk: Desk, who: Resident | None = None, **extra: Any) -> Any:
    body = {"category": "plumbing", "version": None, "normal_hours": 24, "urgent_hours": 2}
    path = "/complaint-rules"
    return (who or desk.admin).inside(desk.society, "PUT", path, {**body, **extra})


def test_the_society_decides_how_long_and_who(desk: Desk) -> None:
    usual = desk.get("/complaint-rules")["items"]
    assert [one["category"] for one in usual] == list(Category)
    assert usual[0]["normal_hours"] == USUAL[Category.PLUMBING].normal
    before = desk.raised()
    staff = str(desk.staff.user_id)
    saved = ok(rule(desk, assignee_id=staff)).json()["items"][0]
    assert (saved["normal_hours"], saved["assignee_left"], saved["version"]) == (24, False, 1)
    refused(rule(desk), 409, "resource.changed")
    assert field_code(rule(desk, version=1, urgent_hours=48)) == (
        "body.urgent_hours",
        "urgent_longer",
    )
    wrong = rule(desk, version=1, assignee_id=str(desk.tenant.user_id))
    assert field_code(wrong) == ("body.assignee_id", "cannot_be_given")
    refused(rule(desk, desk.tenant), 403, "access.denied")

    # It goes to Finn without anybody at the office.
    after = desk.raised()
    assert (after["status"], after["assignee"]) == ("assigned", "Somebody")
    assert kinds(after) == ["raised", "assigned"]
    assert desk.told(desk.staff) == ["C-2027-0002 was given to you"]
    assert desk.seen(before, desk.tenant)["due_at"] == before["due_at"] != after["due_at"]


# A society that is not active, and others


def test_repairs_go_on_while_a_society_is_suspended(desk: Desk) -> None:
    tap = desk.raised()
    desk.town.set_status(desk.society, "suspended")
    desk.assign(tap)
    ok(desk.step(tap, "resolve", desk.staff, note="Done"))
    desk.raised()
    refused(rule(desk), 409, "society.suspended")


def test_another_society_knows_nothing_of_it(desk: Desk) -> None:
    tap = desk.raised()
    other = desk.town.society("Lake View")
    gita = desk.town.person(GITA, other, "society_admin", "secretary")
    path = f"/complaints/{tap['id']}"
    refused(gita.inside(other, "GET", path), 404, "resource.not_found")
    refused(gita.inside(desk.society, "GET", path), 404, "resource.not_found")
    assert ok(gita.inside(other, "GET", "/complaints")).json()["items"] == []


def test_a_later_owner_does_not_see_what_was_shared_before(desk: Desk) -> None:
    tap = desk.raised()
    ok(desk.step(tap, "share", desk.tenant))
    gita, person = desk.with_login("Gita", GITA)
    ok(desk.own(desk.unit, gita, since="2027-01-02"))
    desk.hidden(tap, person)
    desk.hidden(tap, desk.owner)
