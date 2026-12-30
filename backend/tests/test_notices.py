"""Notices through the API: who writes, who publishes, and above all who gets them."""

import uuid
from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import text, update
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.exc import DBAPIError

from app.core.access import DenyAll
from app.modules.access.infrastructure.tables import SocietyMembership
from app.modules.announcements.domain.notices import Audience, Group, Standing, meant_flats
from app.modules.people.infrastructure.tables import Party, Representation
from tests.conftest import context_for
from tests.town import ASHA, BIMAL, CHITRA, DEVAN, WHY, Resident, Town, ok, refused

ESHA, FARAH, GOPAL = (f"900000000{n}" for n in range(5, 8))


class Office:
    """A society with a secretary and an administrator, and flats with people in them."""

    def __init__(self, town: Town) -> None:
        self.town = town
        self.id = town.society()
        self.secretary = town.person(ASHA, self.id, "secretary")
        self.admin = town.person(BIMAL, self.id, "society_admin")

    def post(self, path: str, body: Any = None, by: Resident | None = None) -> Any:
        response = (by or self.admin).inside(self.id, "POST", path, body)
        return ok(response).json() if response.content else ok(response)

    def building(self, name: str) -> str:
        return str(self.post("/structure-nodes", {"kind": "tower", "name": name})["id"])

    def flat(self, label: str, node: str | None = None) -> str:
        items = [{"label": label, "node_id": node}]
        return str(self.post("/units", {"items": items})["items"][0]["id"])

    def entry(self, name: str, person: Resident | None = None) -> str:
        """In the register of people, linked to the login if there is one."""
        party = str(self.post("/parties", {"display_name": name})["id"])
        if person:
            with self.town.app_db.society_transaction(context_for(self.id), DenyAll()) as uow:
                uow.session.execute(
                    update(Party)
                    .where(Party.id == uuid.UUID(party))
                    .values(membership_id=person.membership)
                )
                uow.session.execute(
                    update(SocietyMembership)
                    .where(SocietyMembership.id == person.membership)
                    .values(display_name=name)
                )
        return party

    def own(self, unit: str, party: str) -> None:
        body = {
            "owners": [{"party_id": party}], "primary_party_id": party, "since": "2026-01-01",
            "basis": "resale",
        }  # fmt: skip
        self.post(f"/units/{unit}/ownership", body, by=self.secretary)

    def live(self, unit: str, party: str, kind: str, since: str = "2026-01-01") -> str:
        body = {"kind": kind, "primary_party_id": party, "since": since}
        self.post(f"/units/{unit}/occupancies", body)
        register = self.admin.inside(self.id, "GET", f"/units/{unit}/register").json()
        return str(register["occupancies"][0]["id"])

    def draft(self, by: Resident | None = None, **changes: Any) -> dict[str, Any]:
        return dict(self.post("/notices", notice(**changes), by=by or self.secretary))

    def publish(self, draft: dict[str, Any], send_at: str | None = None) -> dict[str, Any]:
        body = {"version": draft["version"], "send_at": send_at}
        return dict(self.post(f"/notices/{draft['id']}/publish", body, by=self.secretary))

    def send(self, **changes: Any) -> str:
        sent = self.publish(self.draft(**changes))
        self.town.run_workers()
        return str(sent["id"])

    def read(self, notice_id: str) -> dict[str, Any]:
        found = self.secretary.inside(self.id, "GET", f"/notices/{notice_id}")
        return dict(ok(found).json())

    def recipients(self, notice_id: str, show: str = "all") -> list[tuple[str, str | None]]:
        path = f"/notices/{notice_id}/recipients?show={show}"
        items = ok(self.secretary.inside(self.id, "GET", path)).json()["items"]
        return [(one["name"], one["flats"]) for one in items]

    def mine(self, person: Resident) -> list[str]:
        items = ok(person.inside(self.id, "GET", "/my-notices")).json()["items"]
        return [one["id"] for one in items]


def notice(**changes: Any) -> dict[str, Any]:
    changes.setdefault("audience", {"groups": ["everyone"]})
    return {
        "kind": "general", "title": "Painting begins", "body": "From Monday.\nPark elsewhere.",
        "show_until": "2027-02-01", **changes,
    }  # fmt: skip


@pytest.fixture
def office(town: Town) -> Office:
    return Office(town)


# The rule itself


FLAT, OTHER = uuid.uuid7(), uuid.uuid7()
OWNS = Standing(owns={FLAT})
LIVES = Standing(owns={FLAT}, lives_in={FLAT})
RENTS = Standing(lives_in={FLAT}, rents={FLAT})
GUARD, CHAIR = Standing(on_staff=True), Standing(in_committee=True)


@pytest.mark.parametrize(
    ("group", "meant"),
    [
        (Group.EVERYONE, [OWNS, LIVES, RENTS, GUARD, CHAIR]),
        (Group.OWNERS, [OWNS, LIVES]),
        (Group.RESIDENTS, [LIVES, RENTS]),
        (Group.TENANTS, [RENTS]),
        (Group.COMMITTEE, [CHAIR]),
        (Group.STAFF, [GUARD]),
    ],
)
def test_each_group_means_exactly_these(group: Group, meant: list[Standing]) -> None:
    audience = Audience(frozenset({group}))
    for one in (OWNS, LIVES, RENTS, GUARD, CHAIR):
        assert (meant_flats(one, audience, None) is not None) == (one in meant)
        if group in (Group.OWNERS, Group.RESIDENTS, Group.TENANTS):
            assert meant_flats(one, audience, {OTHER}) is None


# Who gets it


def test_a_notice_reaches_exactly_its_audience(office: Office) -> None:
    town = office.town
    chitra, devan, esha, farah = (
        town.person(phone, office.id) for phone in (CHITRA, DEVAN, ESHA, FARAH)
    )
    guard = town.person(GOPAL, office.id, "security_guard")
    north, south = office.building("North"), office.building("South")
    n1, n2, s1 = office.flat("N-1", north), office.flat("N-2", north), office.flat("S-1", south)
    # Chitra lives in her own N-1 and has let S-1 to Devan. Esha owns N-2, where Farah's household
    # lives, and Hari has no login.
    c, d = office.entry("Chitra", chitra), office.entry("Devan", devan)
    e, f, h = office.entry("Esha", esha), office.entry("Farah", farah), office.entry("Hari")
    for unit, party in ((n1, c), (s1, c), (n2, e)):
        office.own(unit, party)
    office.live(n1, c, "owner")
    office.live(s1, d, "let")
    home = office.live(n2, f, "let")
    office.post(f"/occupancies/{home}/occupants", {"party_id": h, "relationship": "parent"})
    # A tenant who has moved out is not told any more.
    gone = office.entry("Gone")
    left = office.flat("S-2", south)
    old = office.live(left, gone, "let")
    office.post(f"/occupancies/{old}/end", {"on": "2027-01-10", "reason": "moved out"})

    people = {"Chitra": chitra, "Devan": devan, "Esha": esha, "Farah": farah, "guard": guard}

    def check(audience: dict[str, Any], *expected: tuple[str, str | None]) -> None:
        counted = office.post("/notice-audiences", audience)
        sent = office.send(audience=audience)
        assert office.recipients(sent) == list(expected), audience
        reach = office.read(sent)["reach"]
        assert reach["told"] == counted["with_login"]
        assert reach["without_app"] == counted["without_login"]
        assert reach["told"] + reach["without_app"] == len(expected)
        names = {name for name, _ in expected}
        for name, person in people.items():
            assert (sent in office.mine(person)) == (name in names), (audience, name)
            got = person.inside(office.id, "GET", f"/my-notices/{sent}").status_code
            assert got == (200 if name in names else 404)

    check({"groups": ["owners"]}, ("Chitra", "N-1, S-1"), ("Esha", "N-2"))
    check(
        {"groups": ["residents"]},
        ("Chitra", "N-1"), ("Farah", "N-2"), ("Hari", "N-2"), ("Devan", "S-1"),
    )  # fmt: skip
    check({"groups": ["tenants"]}, ("Farah", "N-2"), ("Hari", "N-2"), ("Devan", "S-1"))
    check(
        {"groups": ["residents"], "node_ids": [north]},
        ("Chitra", "N-1"), ("Farah", "N-2"), ("Hari", "N-2"),
    )  # fmt: skip
    check({"groups": ["owners", "tenants"], "unit_ids": [s1]}, ("Chitra", "S-1"), ("Devan", "S-1"))
    check({"groups": ["owners"], "node_ids": [south], "unit_ids": [n2]},
          ("Esha", "N-2"), ("Chitra", "S-1"))  # fmt: skip

    everyone = office.send()
    assert sorted(name for name, _ in office.recipients(everyone)) == [
        "Chitra", "Devan", "Esha", "Farah", "Hari", "Somebody", "Somebody", "Somebody",
    ]  # fmt: skip
    assert office.recipients(everyone, "without_app") == [("Hari", "N-2")]
    committee = office.send(audience={"groups": ["committee", "staff"]})
    assert office.read(committee)["reach"]["told"] == 2
    assert committee in office.mine(guard)
    assert committee not in office.mine(chitra)


def test_whoever_acts_for_an_owner_is_told_instead(office: Office) -> None:
    town = office.town
    chitra = town.person(CHITRA, office.id)
    unit, company = office.flat("A-1"), office.entry("Sunrise Traders")
    office.own(unit, company)
    person = office.entry("Chitra", chitra)
    before = office.send(audience={"groups": ["owners"]})
    assert office.recipients(before, "without_app") == [("Sunrise Traders", "A-1")]
    with town.app_db.society_transaction(context_for(office.id), DenyAll()) as uow:
        uow.session.add(
            Representation(
                id=uuid.uuid7(), society_id=office.id, representative_id=uuid.UUID(person),
                represented_id=uuid.UUID(company), basis="company_signatory",
                powers=["manage_household"], document="d", status="active",
                period=Range(date(2027, 1, 1), None), proposed_at=town.clock.now(),
            )
        )  # fmt: skip
    after = office.send(audience={"groups": ["owners"]})
    assert office.recipients(after) == [("Chitra", "A-1")]
    # The earlier one is still current, so she sees that too.
    assert office.mine(chitra) == [after, before]


def test_a_newcomer_sees_what_is_current_and_not_what_is_over(office: Office) -> None:
    town = office.town
    unit = office.flat("A-1")
    office.own(unit, office.entry("Esha", town.person(ESHA, office.id)))
    residents = {"groups": ["residents"]}
    office.live(unit, office.entry("Before"), "let")
    current = office.send(audience=residents)
    over = office.send(audience=residents, show_until="2027-01-15")
    for_owners = office.send(audience={"groups": ["owners"]})
    chitra = town.person(CHITRA, office.id)
    assert office.mine(chitra) == []
    party = office.entry("Chitra", chitra)
    office.post(
        f"/occupancies/{office_home(office, unit)}/end", {"on": "2027-01-15", "reason": "left"}
    )
    office.live(unit, party, "let", since="2027-01-15")
    assert office.mine(chitra) == [over, current]
    town.clock.advance(timedelta(minutes=4))
    # It never was in her inbox, so nothing says that she did not read it.
    (first, _) = chitra.inside(office.id, "GET", "/my-notices").json()["items"]
    assert (first["unread"], first["current"]) == (False, True)
    ok(chitra.inside(office.id, "POST", f"/my-notices/{current}/read"))
    refused(chitra.inside(office.id, "GET", f"/my-notices/{for_owners}"), 404, "resource.not_found")

    town.clock.advance(timedelta(days=1))
    chitra = town.person(CHITRA)
    assert office.mine(chitra) == [current]


def office_home(office: Office, unit: str) -> str:
    register = office.admin.inside(office.id, "GET", f"/units/{unit}/register").json()
    return str(register["occupancies"][0]["id"])


# From the draft to the members


def test_a_draft_is_checked_by_somebody_who_may_publish(office: Office) -> None:
    chitra = office.town.person(CHITRA, office.id, "committee_member")
    draft = office.draft(by=office.admin)
    path = f"/notices/{draft['id']}"
    body = {"version": 1}
    refused(office.admin.inside(office.id, "POST", f"{path}/publish", body), 403, "access.denied")
    refused(chitra.inside(office.id, "GET", path), 404, "resource.not_found")
    refused(chitra.inside(office.id, "POST", "/notices", notice()), 403, "access.denied")

    office.post(f"{path}/submit")
    changed = {**notice(title="Painting is late"), "version": 2}
    closed = office.admin.inside(office.id, "PUT", path, changed)
    refused(closed, 409, "announcements.notice_not_open")
    returned = office.post(f"{path}/return", {"reason": "Say which wing"}, by=office.secretary)
    assert (returned["status"], returned["reject_reason"]) == ("draft", "Say which wing")
    saved = ok(office.admin.inside(office.id, "PUT", path, {**changed, "version": 3})).json()
    office.post(f"{path}/submit")

    # Somebody else changed it after the secretary had read it.
    late = office.secretary.inside(
        office.id, "POST", f"{path}/publish", {"version": saved["version"]}
    )
    refused(late, 409, "resource.changed")
    published = office.publish(office.read(draft["id"]))
    assert published["status"] == "scheduled"
    office.town.run_workers()
    sent = office.read(draft["id"])
    assert (sent["status"], sent["title"]) == ("sent", "Painting is late")
    assert ok(chitra.inside(office.id, "GET", path)).json()["reach"]["told"] == 3
    # Whatever they were told stays as it was.
    again = office.admin.inside(office.id, "PUT", path, {**changed, "version": sent["version"]})
    refused(again, 409, "announcements.notice_not_open")
    with pytest.raises(DBAPIError, match="never changes"):
        with office.town.app_db.society_transaction(context_for(office.id), DenyAll()) as uow:
            uow.session.execute(text("UPDATE announcements.notice SET body = 'x'"))
    notices = [one for one in office.town.audited(office.id) if ".notice." in one]
    assert [one.rsplit(".", 1)[1] for one in notices] == [
        "submitted", "returned", "submitted", "published",
    ]  # fmt: skip


def test_reading_a_notice_shows_in_the_office(office: Office) -> None:
    sent = office.send(title="Water", kind="service", body="No water\n\nfrom ten " + "x" * 300)
    (alert, *_) = office.town.phones.alerts
    assert alert.source_id == uuid.UUID(sent)
    inbox = office.admin.inside(office.id, "GET", "/my-notifications").json()
    (item,) = inbox["items"]
    assert (item["category"], item["title"], item["source_id"]) == ("service", "Water", sent)
    assert item["body"].startswith("No water from ten")
    assert len(item["body"]) <= 160
    assert len(office.recipients(sent, "unread")) == 2
    ok(office.admin.inside(office.id, "POST", f"/my-notices/{sent}/read"))
    assert office.admin.inside(office.id, "GET", "/my-notifications").json()["unread"] == 0
    assert len(office.recipients(sent, "unread")) == 1
    assert office.read(sent)["reach"] == {
        "told": 2, "read": 1, "alerts_sent": 2, "alerts_waiting": 0, "alerts_failed": 0,
        "without_app": 0,
    }  # fmt: skip


def test_a_notice_can_wait_and_can_be_stopped(office: Office) -> None:
    town = office.town
    soon = (town.clock.now() + timedelta(minutes=4)).isoformat()
    waits, stopped = (office.publish(office.draft(), soon) for _ in range(2))
    assert town.run_workers() == 0
    office.post(f"/notices/{stopped['id']}/withdraw", WHY, by=office.secretary)
    town.clock.advance(timedelta(minutes=4))
    town.run_workers()
    assert office.read(waits["id"])["status"] == "sent"
    assert office.recipients(stopped["id"]) == []
    assert office.mine(office.admin) == [waits["id"]]


def test_a_withdrawn_notice_disappears_for_members(office: Office) -> None:
    sent = office.send()
    office.post(f"/notices/{sent}/withdraw", WHY, by=office.secretary)
    assert office.mine(office.admin) == []
    refused(office.admin.inside(office.id, "GET", f"/my-notices/{sent}"), 404, "resource.not_found")
    assert office.admin.inside(office.id, "GET", "/my-notifications").json()["items"] == []
    kept = office.read(sent)
    assert (kept["status"], kept["withdraw_reason"]) == ("withdrawn", WHY["reason"])
    assert kept["reach"]["told"] == 2


def test_a_waiting_notice_is_not_sent_when_the_society_is_suspended(office: Office) -> None:
    town = office.town
    draft = office.draft()
    office.publish(draft)
    town.set_status(office.id, "suspended")
    town.run_workers()
    assert office.read(draft["id"])["status"] == "failed"
    town.set_status(office.id, "active")
    office.publish(office.read(draft["id"]))
    town.run_workers()
    assert office.read(draft["id"])["status"] == "sent"


def test_lists_are_paged_and_sorted_by_when_it_was_sent(office: Office) -> None:
    town = office.town
    first = office.draft()
    sent = []
    for n in range(3):
        sent.append(office.send(title=f"Notice {n}"))
        town.clock.advance(timedelta(seconds=1))
    office.publish(first)
    town.run_workers()
    for person, path in ((office.secretary, "/notices"), (office.admin, "/my-notices")):
        seen: list[str] = []
        query = "?limit=2"
        while query:
            page = ok(person.inside(office.id, "GET", f"{path}{query}")).json()
            seen += [one["id"] for one in page["items"]]
            query = f"?limit=2&cursor={page['next_cursor']}" if page["next_cursor"] else ""
        assert seen == [first["id"], *reversed(sent)]
    refused(
        office.secretary.inside(office.id, "GET", "/notices?cursor=nonsense"), 422,
        "request.invalid",
    )  # fmt: skip
    assert office.secretary.inside(office.id, "GET", "/notices?show=open").json()["items"] == []


# What is refused


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"audience": {"groups": []}}, "choose_group"),
        (
            {"audience": {"groups": ["staff"], "node_ids": [str(uuid.uuid7())]}},
            "group_has_no_place",
        ),
        ({"audience": {"groups": ["owners"], "unit_ids": [str(uuid.uuid7())]}}, "unknown_place"),
        ({"audience": {"groups": ["owners"], "node_ids": [str(uuid.uuid7())]}}, "unknown_place"),
        ({"show_until": "2027-01-14"}, "in_the_past"),
        ({"show_until": "2029-01-14"}, "too_far_ahead"),
        ({"kind": "emergency"}, "emergency_apart"),
        ({"urgent": True}, "not_urgent"),
    ],
)
def test_a_draft_that_makes_no_sense_is_refused(
    office: Office, change: dict[str, Any], code: str
) -> None:
    response = office.secretary.inside(office.id, "POST", "/notices", notice(**change))
    body = refused(response, 422, "request.invalid")
    assert [one["code"] for one in body["errors"]] == [code]


def test_publishing_needs_somebody_to_tell_and_a_sensible_day(office: Office) -> None:
    nobody = office.draft(audience={"groups": ["tenants"]})
    path = f"/notices/{nobody['id']}/publish"
    refused(
        office.secretary.inside(office.id, "POST", path, {"version": 1}), 409,
        "announcements.nobody_meant",
    )  # fmt: skip
    path = f"/notices/{office.draft()['id']}/publish"
    for when, code in (("2027-02-03T10:00:00Z", "after_last_day"),
                       ("2027-12-03T10:00:00Z", "too_far_ahead")):  # fmt: skip
        body = {"version": 1, "send_at": when}
        found = refused(
            office.secretary.inside(office.id, "POST", path, body), 422, "request.invalid"
        )
        assert found["errors"][0]["code"] == code


# Emergencies


def test_an_emergency_goes_out_at_once_after_a_confirmation(office: Office) -> None:
    town = office.town
    manager = town.person(CHITRA, office.id, "facility_manager")
    guard = town.person(DEVAN, office.id, "security_guard")
    off = {"category": "community", "push": False}
    ok(guard.inside(office.id, "PUT", "/my-alert-choices", off))
    town.set_status(office.id, "suspended")

    audience = {"groups": ["everyone"]}
    body = {"title": "Gas leak", "body": "Leave the building.", "audience": audience}

    def send(by: Resident, people: int, key: str = "key-00000001") -> Any:
        return by.client.post(
            f"/api/v1/societies/{office.id}/emergency-notices",
            json={**body, "confirmed": {"with_login": people, "without_login": 0}},
            headers={"Authorization": f"Bearer {by.token}", "Idempotency-Key": key},
        )

    refused(send(guard, 4), 403, "access.denied")
    count = ok(manager.inside(office.id, "POST", "/notice-audiences", audience)).json()
    assert count == {"with_login": 4, "without_login": 0}
    refused(send(manager, 3), 409, "announcements.audience_changed")
    sent = ok(send(manager, 4)).json()
    # A second tap does not send it twice.
    assert ok(send(manager, 4)).json()["id"] == sent["id"]
    assert (sent["status"], sent["reach"]["told"]) == ("sent", 4)
    assert office.mine(guard) == [sent["id"]]
    town.run_workers()
    assert len(town.phones.alerts) == 4
    assert {one.text for one in town.phones.alerts} == {
        "EMERGENCY notice from your society. Open the app now."
    }
    # Any other notice waits until the suspension is over.
    refused(
        office.secretary.inside(office.id, "POST", "/notices", notice()), 409, "society.suspended"
    )


# The days before a general meeting. The clock stands at 15 January 2027


@pytest.mark.parametrize(
    ("kind", "on", "needed", "send_by", "given", "too_late"),
    [
        # Neither the 15th nor the day of the meeting counts.
        ("annual", "2027-01-30", 14, "2027-01-15", 14, False),
        ("annual", "2027-01-29", 14, "2027-01-14", 13, True),
        ("special", "2027-01-21", 5, "2027-01-15", 5, False),
        ("special", "2027-01-20", 5, "2027-01-14", 4, True),
        ("redevelopment", "2027-01-29", 14, "2027-01-14", 13, True),
        ("other", "2027-01-16", None, None, 0, False),
        ("annual", "2027-01-15", 14, "2026-12-31", 0, True),
    ],
)
def test_the_days_before_a_meeting_are_clear_days(
    office: Office, kind: str, on: str, needed: int | None, send_by: str | None, given: int,
    too_late: bool,
) -> None:  # fmt: skip
    found = office.post("/meeting-notice-checks", {"kind": kind, "on": on}, by=office.secretary)
    assert found == {
        "kind": kind, "on": on, "days_needed": needed, "send_by": send_by, "days_given": given,
        "too_late": too_late,
    }  # fmt: skip


def meeting(kind: str, on: str) -> dict[str, Any]:
    return {"kind": "meeting", "meeting": {"kind": kind, "on": on}}


def test_a_late_notice_of_a_meeting_needs_somebody_who_agrees_to_it(office: Office) -> None:
    late = office.draft(**meeting("annual", "2027-01-25"))
    assert late["meeting"]["too_late"]
    path = f"/notices/{late['id']}/publish"
    refused(
        office.secretary.inside(office.id, "POST", path, {"version": 1}), 409,
        "announcements.meeting_notice_too_late",
    )  # fmt: skip
    assert office.read(late["id"])["status"] == "draft"
    office.post(path, {"version": 1, "accept_short_notice": True}, by=office.secretary)
    office.town.run_workers()
    office.town.clock.advance(timedelta(days=30))
    office.secretary = office.town.person(ASHA)
    # It stays counted from the day on which it was sent.
    assert office.read(late["id"])["meeting"]["days_given"] == 9
    with office.town.app_db.society_transaction(context_for(office.id), DenyAll()) as uow:
        record = uow.session.execute(
            text(
                "SELECT changes FROM audit.audit_record"
                " WHERE action = 'announcements.notice.published'"
            )
        ).scalar_one()
    assert record["clear_days"]["old"] == "14"
    assert record["clear_days"]["new"] == "9"


def test_a_notice_for_later_is_counted_from_the_day_it_goes_out(office: Office) -> None:
    draft = office.draft(**meeting("special", "2027-01-25"))
    assert not draft["meeting"]["too_late"]
    path = f"/notices/{draft['id']}/publish"
    # Late in the evening of the 19th in India, which is the last day, and then the 20th.
    body = {"version": 1, "send_at": "2027-01-20T00:10:00+05:30"}
    refused(
        office.secretary.inside(office.id, "POST", path, body), 409,
        "announcements.meeting_notice_too_late",
    )  # fmt: skip
    over = {"version": 1, "send_at": "2027-01-26T10:00:00+05:30"}
    found = refused(office.secretary.inside(office.id, "POST", path, over), 422, "request.invalid")
    assert found["errors"][0]["code"] == "after_meeting"
    sent = office.post(path, {**body, "send_at": "2027-01-19T23:50:00+05:30"}, by=office.secretary)
    assert (sent["status"], sent["meeting"]["days_given"]) == ("scheduled", 5)


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"kind": "meeting"}, "needs_meeting"),
        ({"meeting": {"kind": "annual", "on": "2027-02-20"}}, "needs_meeting"),
        (meeting("annual", "2027-01-14"), "in_the_past"),
    ],
)
def test_only_a_meeting_has_a_day_and_it_is_still_to_come(
    office: Office, change: dict[str, Any], code: str
) -> None:
    response = office.secretary.inside(office.id, "POST", "/notices", notice(**change))
    body = refused(response, 422, "request.invalid")
    assert [one["code"] for one in body["errors"]] == [code]


def test_the_day_of_a_meeting_cannot_change_after_the_notice_was_sent(office: Office) -> None:
    sent = office.send(**meeting("special", "2027-02-20"))
    with (
        pytest.raises(DBAPIError, match="never changes"),
        office.town.app_db.society_transaction(context_for(office.id), DenyAll()) as uow,
    ):
        uow.session.execute(
            text("UPDATE announcements.notice SET meeting_on = '2027-02-21' WHERE id = :id"),
            {"id": sent},
        )
