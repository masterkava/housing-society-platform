"""From an owner's wish to let a flat to the day on which the tenant moves in."""

from datetime import timedelta
from typing import Any

import pytest

from app.modules.access.domain.catalogue import MEMBER_PERMISSIONS
from tests.test_property import Office, names
from tests.town import BIMAL, DEVAN, WHY, Resident, Town, ok, refused

LEE = "9000000005"
CHECKS = ("identity", "agreement", "police")


class Letting(Office):
    """An owner with a login, and an empty flat."""

    def __init__(self, town: Town) -> None:
        super().__init__(town)
        self.unit = self.flat()
        self.owner_party, self.owner = self.with_login("Owner", BIMAL)
        ok(self.own(self.unit, self.owner_party))

    def ask(self, who: Resident | None = None, **extra: Any) -> Any:
        body = {
            "starts_on": "2027-02-01",
            "ends_on": "2027-12-31",
            "children_count": 1,
            "people": [
                {"name": "Lee Chen", "phone": LEE},
                {"name": "Mei Chen", "relationship": "spouse"},
            ],
            **extra,
        }
        return self.post(f"/units/{self.unit}/tenant-applications", body, who or self.owner)

    def step(self, found: Any, what: str, who: Resident | None = None, body: Any = WHY) -> Any:
        return self.post(f"/tenant-applications/{found['id']}/{what}", body, who or self.secretary)

    def check(self, found: Any, kind: str, state: str = "done", note: str | None = None) -> Any:
        path = f"/tenant-applications/{found['id']}/checks"
        body = {"kind": kind, "state": state, "note": note}
        return self.secretary.inside(self.society, "PUT", path, body)


@pytest.fixture
def letting(town: Town) -> Letting:
    return Letting(town)


def test_an_owner_asks_and_the_tenant_gets_access_on_the_first_day(letting: Letting) -> None:
    found = ok(letting.ask()).json()
    # The owner confirmed it by handing it in.
    assert (found["status"], found["people"][0]["contact_hints"]) == (
        "under_verification",
        ["••••••0005"],
    )
    listed = letting.get("/tenant-applications", letting.secretary)["items"]
    assert [(one["tenant"], one["unit_label"]) for one in listed] == [("Lee Chen", "A-101")]
    refused(letting.step(found, "approve"), 409, "residency.checks_open")
    refused(letting.step(found, "approve", letting.owner), 403, "access.denied")
    for kind in ("identity", "agreement"):
        ok(letting.check(found, kind))
    refused(letting.check(found, "police", "waived"), 422, "request.invalid")
    ok(letting.check(found, "police", "waived", "renewal of last year's check"))
    # Until then the tenant is not in the register.
    assert "Lee Chen" not in names(letting.get("/parties")["items"])
    done = ok(letting.step(found, "approve")).json()
    assert [step["status"] for step in done["steps"]] == [
        "draft",
        "under_verification",
        "approved",
    ]

    (home,) = letting.get(f"/units/{letting.unit}/register")["occupancies"]
    assert (home["since"], home["children_count"], home["lease"]["ends"]) == (
        "2027-02-01",
        1,
        "2027-12-31",
    )
    assert [(one["display_name"], one["relationship"]) for one in home["occupants"]] == [
        ("Lee Chen", "primary"),
        ("Mei Chen", "spouse"),
    ]
    tenant = letting.town.person(LEE)
    party = letting.get(f"/parties/{home['primary']['id']}")
    ok(letting.post(f"/contact-points/{party['contacts'][0]['id']}/invite"))
    ok(tenant.accept(tenant.offers()[0]["id"]))
    assert letting.homes(tenant) == []
    letting.town.clock.advance(timedelta(days=17))
    tenant, letting.secretary = letting.town.person(LEE), letting.town.person("9000000003")
    assert len(letting.homes(tenant)) == 1
    assert tenant.permissions(letting.society) == MEMBER_PERMISSIONS
    too_early = {"on": "2027-01-31"}
    refused(letting.step(found, "move-in", body=too_early), 422, "request.invalid")
    moved = ok(letting.step(found, "move-in", body={"on": "2027-02-01"})).json()
    assert (moved["status"], moved["moved_in_on"]) == ("moved_in", "2027-02-01")
    refused(letting.step(found, "no-show"), 409, "residency.not_now")


def test_the_office_needs_the_owners_word(letting: Letting) -> None:
    found = ok(letting.ask(letting.admin)).json()
    assert (found["status"], found["checks"]) == ("submitted", [])
    refused(letting.check(found, "police"), 409, "residency.not_now")
    refused(letting.step(found, "confirm", letting.admin, {}), 422, "request.invalid")
    agreed = ok(letting.step(found, "confirm", letting.owner, {})).json()
    assert (agreed["status"], agreed["confirmation_document"]) == ("under_verification", None)
    second = ok(letting.ask(letting.admin)).json()
    letter = {"document": "letter of 2 January"}
    agreed = ok(letting.step(second, "confirm", letting.admin, letter)).json()
    assert agreed["confirmation_document"] == "letter of 2 January"


def test_a_draft_and_a_question_can_be_answered(letting: Letting) -> None:
    draft = ok(letting.ask(hand_in=False)).json()
    assert letting.get("/tenant-applications", letting.secretary)["items"] == []
    path = f"/tenant-applications/{draft['id']}"
    body = {
        "version": draft["version"],
        "starts_on": "2027-02-01",
        "ends_on": "2028-01-01",
        "people": [{"name": "Lee Chen"}],
    }
    # Leaving the number out keeps it.
    changed = ok(letting.owner.inside(letting.society, "PUT", path, body)).json()
    assert changed["people"][0]["contact_hints"] == ["••••••0005"]
    refused(letting.owner.inside(letting.society, "PUT", path, body), 409, "resource.changed")
    ok(letting.step(draft, "hand-in", letting.owner, None))
    refused(letting.owner.inside(letting.society, "PUT", path, body), 409, "residency.not_now")
    ok(letting.check(draft, "identity"))
    asked = ok(letting.step(draft, "ask", body={"reason": "Which agency wrote it?"})).json()
    assert asked["steps"][-1]["reason"] == "Which agency wrote it?"
    answer = body | {"version": asked["version"], "agreement": "agency A, no. 7"}
    ok(letting.owner.inside(letting.society, "PUT", path, answer))
    again = ok(letting.step(draft, "hand-in", letting.owner, None)).json()
    # What was checked stays checked.
    assert again["status"] == "under_verification"
    assert [check["state"] for check in again["checks"]] == ["done", "pending", "pending"]


def test_an_application_needs_a_way_to_reach_the_tenant(letting: Letting) -> None:
    wrong = letting.ask(people=[{"name": "Lee Chen"}])
    refused(wrong, 422, "request.invalid")
    assert wrong.json()["errors"][0]["field"] == "body.people.0.phone"
    assert letting.get("/my-tenant-applications", letting.owner)["items"] == []
    bad = letting.ask(people=[{"name": "Lee Chen", "phone": "12"}])
    assert bad.json()["errors"][0]["code"] == "phone_invalid"


def test_owners_see_only_their_own_time(letting: Letting) -> None:
    found = ok(letting.ask()).json()
    buyer_party, buyer = letting.with_login("Buyer", DEVAN)
    refused(letting.ask(buyer), 403, "access.denied")
    path = f"/tenant-applications/{found['id']}"
    refused(buyer.inside(letting.society, "GET", path), 403, "access.denied")
    ok(letting.own(letting.unit, buyer_party, since="2027-01-15"))
    refused(letting.owner.inside(letting.society, "GET", path), 403, "access.denied")
    refused(buyer.inside(letting.society, "GET", path), 404, "resource.not_found")
    assert letting.get("/my-tenant-applications", buyer)["items"] == []
    refused(buyer.inside(letting.society, "GET", "/tenant-applications"), 403, "access.denied")
    # The old owner's wish does not bind the new one.
    for kind in CHECKS:
        ok(letting.check(found, kind))
    refused(letting.step(found, "approve"), 409, "residency.owner_changed")
    ok(letting.step(found, "reject"))


def test_a_flat_that_is_still_lived_in_is_not_given_twice(letting: Letting) -> None:
    letting.move_in(letting.unit, letting.party("Present tenant"))
    found = ok(letting.ask()).json()
    for kind in CHECKS:
        ok(letting.check(found, kind))
    refused(letting.step(found, "approve"), 409, "property.household_present")
    # Nothing of it was saved.
    assert "Lee Chen" not in names(letting.get("/parties")["items"])


def test_nobody_came(letting: Letting) -> None:
    found = ok(letting.ask()).json()
    for kind in CHECKS:
        ok(letting.check(found, kind))
    ok(letting.step(found, "approve"))
    refused(letting.step(found, "withdraw", letting.owner), 409, "residency.not_now")
    ok(letting.step(found, "no-show"))
    assert letting.get(f"/units/{letting.unit}/register")["occupancies"] == []
    # The same person is recognised the next time.
    again = ok(letting.ask()).json()
    for kind in CHECKS:
        ok(letting.check(again, kind))
    ok(letting.step(again, "approve"))
    assert names(letting.get("/parties?q=chen")["items"]) == ["Lee Chen", "Mei Chen", "Mei Chen"]


def test_the_secretary_does_not_decide_about_their_own_flat(town: Town) -> None:
    letting = Letting(town)
    own = letting.get("/my-record", letting.secretary)["party"]
    unit = letting.unit = letting.flat("A-102")
    ok(letting.own(unit, own))
    found = ok(letting.ask(letting.secretary)).json()
    for kind in CHECKS:
        ok(letting.check(found, kind))
    refused(letting.step(found, "approve"), 403, "property.own_record")
    chair = town.person(DEVAN, letting.society, "chairman")
    ok(letting.step(found, "approve", chair))
