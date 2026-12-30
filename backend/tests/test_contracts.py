"""Maintenance contracts through the API: the register, and who is reminded when."""

import uuid
from datetime import date, timedelta
from typing import Any

import pytest

from app.modules.assets.domain.contracts import ContractState, Term, state_on
from tests.files import PDF, send_file
from tests.town import ASHA, BIMAL, CHITRA, DEVAN, WHY, Resident, Town, ok, refused

ESHA, FARAH, GOPAL = (f"900000000{n}" for n in range(5, 8))
# The clock of the tests stands at 15 January 2027.
LAST = "2027-03-31"


class Office:
    def __init__(self, town: Town) -> None:
        self.town = town
        self.id = town.society()
        self.secretary = town.person(ASHA, self.id, "secretary")
        self.path = "/maintenance-contracts"

    def post(self, path: str, body: Any, by: Resident | None = None) -> Any:
        who = by or self.secretary
        return who.client.post(
            f"/api/v1/societies/{self.id}{self.path}{path}",
            json=body,
            headers={
                "Authorization": f"Bearer {who.token}",
                "Idempotency-Key": uuid.uuid4().hex,
            },
        )

    def add(self, **changes: Any) -> dict[str, Any]:
        return dict(ok(self.post("", contract(**changes))).json())

    def renew(self, before: dict[str, Any], **changes: Any) -> Any:
        body = contract(**{"starts_on": "2027-04-01", "ends_on": "2028-03-31", **changes})
        return self.post(f"/{before['id']}/renew", body)

    def close(self, one: dict[str, Any]) -> Any:
        return self.post(f"/{one['id']}/close", WHY)

    def read(self, one: dict[str, Any]) -> dict[str, Any]:
        found = self.secretary.inside(self.id, "GET", f"{self.path}/{one['id']}")
        return dict(ok(found).json())

    def listed(self, show: str = "current") -> list[str]:
        """Read two at a time, so that the pages are tested as well."""
        found: list[str] = []
        cursor = ""
        while True:
            path = f"{self.path}?show={show}&limit=2{cursor}"
            page = ok(self.secretary.inside(self.id, "GET", path)).json()
            found += [one["covers"] for one in page["items"]]
            if page["next_cursor"] is None:
                return found
            cursor = f"&cursor={page['next_cursor']}"

    def told(self, person: Resident | None = None) -> list[tuple[str, str]]:
        inbox = (person or self.secretary).inside(self.id, "GET", "/my-notifications")
        return [(one["title"], one["body"]) for one in ok(inbox).json()["items"]]

    def morning_of(self, day: date) -> None:
        """9:00 in India."""
        clock = self.town.clock
        clock.current = clock.current.replace(
            year=day.year, month=day.month, day=day.day, hour=3, minute=30
        )
        self.sign_in_again()

    def sign_in_again(self) -> None:
        """Sessions do not last as long as the time that passes in these tests."""
        self.secretary = self.town.person(ASHA)


def contract(**changes: Any) -> dict[str, Any]:
    return {
        "kind": "lift", "covers": "Both lifts", "company": "Example Lifts",
        "starts_on": "2026-04-01", "ends_on": LAST, "amount": "64000", **changes,
    }  # fmt: skip


@pytest.fixture
def office(town: Town) -> Office:
    return Office(town)


@pytest.mark.parametrize(
    ("day", "renewed", "expected"),
    [
        (date(2026, 6, 30), False, ContractState.UPCOMING),
        (date(2026, 7, 1), False, ContractState.RUNNING),
        (date(2027, 5, 30), False, ContractState.RUNNING),
        (date(2027, 5, 31), False, ContractState.ENDING),
        (date(2027, 6, 30), False, ContractState.ENDING),
        (date(2027, 7, 1), False, ContractState.LAPSED),
        (date(2027, 6, 30), True, ContractState.RUNNING),
        (date(2027, 7, 1), True, ContractState.RENEWED),
    ],
)
def test_where_a_contract_stands_follows_from_its_days(
    day: date, renewed: bool, expected: ContractState
) -> None:
    term = Term(date(2026, 7, 1), date(2027, 6, 30))
    assert state_on(day, term, closed=False, renewed=renewed) is expected
    assert state_on(day, term, closed=True, renewed=renewed) is ContractState.CLOSED


def test_people_are_reminded_once_thirty_days_before_the_end(office: Office) -> None:
    town = office.town
    others = {
        "society_admin": BIMAL, "chairman": CHITRA, "treasurer": DEVAN,
        "facility_manager": ESHA, "committee_member": FARAH, "accountant": GOPAL,
    }  # fmt: skip
    for role, phone in others.items():
        town.person(phone, office.id, role)
    one = office.add()
    assert (one["state"], one["remind_on"]) == ("running", "2027-03-01")
    office.morning_of(date(2027, 3, 1))
    town.clock.advance(timedelta(hours=-1))
    town.run_workers()
    assert office.told() == []
    town.clock.advance(timedelta(hours=1))
    town.run_workers()
    expected = [
        (
            "A maintenance contract ends on 31 March 2027",
            "Both lifts, with Example Lifts. Renew it, or close it if it is no longer needed.",
        )
    ]
    assert office.told() == expected
    hears = {role for role, phone in others.items() if office.told(town.person(phone)) == expected}
    assert hears == {"society_admin", "chairman", "treasurer", "facility_manager"}
    # What a locked phone shows names nothing.
    assert {alert.text for alert in town.phones.alerts} == {
        "A maintenance contract of your society ends soon."
    }
    assert office.read(one)["state"] == "ending"
    town.clock.advance(timedelta(days=31))
    town.run_workers()
    office.sign_in_again()
    assert office.told() == expected


def test_with_less_than_thirty_days_left_people_are_told_at_once(office: Office) -> None:
    office.add(covers="Lift", ends_on="2027-01-20")
    office.add(covers="Old lift", ends_on="2027-01-14")
    office.town.run_workers()
    ((title, body),) = office.told()
    assert "20 January 2027" in title
    assert body.startswith("Lift, with")


def test_a_renewed_or_closed_contract_reminds_nobody(office: Office) -> None:
    renewed, closed = office.add(), office.add(covers="Pump")
    following = ok(office.renew(renewed)).json()
    assert ok(office.close(closed)).json()["state"] == "closed"
    office.morning_of(date(2027, 3, 1))
    office.town.run_workers()
    assert office.told() == []
    # The renewal was a mistake, so the reminder that was skipped is sent now.
    ok(office.close(following))
    office.town.run_workers()
    assert len(office.told()) == 1
    assert office.read(renewed)["renewed_by"] is None


def test_another_last_day_is_another_reminder(office: Office) -> None:
    one = office.add()
    path = f"{office.path}/{one['id']}"
    body = contract(ends_on="2027-04-10", version=1)
    ok(office.secretary.inside(office.id, "PUT", path, body))
    office.morning_of(date(2027, 3, 1))
    office.town.run_workers()
    assert office.told() == []
    office.morning_of(date(2027, 3, 11))
    office.town.run_workers()
    assert [title for title, _ in office.told()] == ["A maintenance contract ends on 10 April 2027"]
    refused(office.secretary.inside(office.id, "PUT", path, body), 409, "resource.changed")


def test_a_renewal_is_the_next_term_and_keeps_the_one_before(office: Office) -> None:
    one = office.add()
    following = ok(office.renew(one, company="Other Lifts", amount="70000.50")).json()
    assert (following["state"], following["renews_id"]) == ("upcoming", one["id"])
    assert following["amount"] == "70000.50"
    before = office.read(one)
    assert (before["company_name"], before["amount"]) == ("Example Lifts", "64000.00")
    assert before["renewed_by"] == following["id"]
    refused(office.renew(one), 409, "assets.already_renewed")
    refused(office.close(one), 409, "assets.already_renewed")
    early = office.renew(following, starts_on="2027-04-01")
    assert refused(early, 422, "request.invalid")["errors"][0]["code"] == "before_last_term"


def test_the_list_begins_with_what_ends_first_and_keeps_what_lapsed(office: Office) -> None:
    lapsed = office.add(covers="Lapsed", ends_on="2026-12-31")
    renewed = office.add(covers="Renewed", ends_on="2026-11-30")
    ok(office.renew(renewed, covers="Next", starts_on="2026-12-01", ends_on="2027-11-30"))
    office.add(covers="Running")
    office.add(covers="Also running")
    assert office.listed() == ["Lapsed", "Running", "Also running", "Next"]
    assert office.listed("past") == ["Renewed"]
    ok(office.close(lapsed))
    assert office.listed() == ["Running", "Also running", "Next"]
    assert office.listed("past") == ["Lapsed", "Renewed"]
    refused(
        office.secretary.inside(office.id, "GET", f"{office.path}?cursor=nonsense"),
        422, "request.invalid",
    )  # fmt: skip


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"ends_on": "2026-03-31"}, "before_start"),
        ({"company": None}, "choose_company"),
        ({"vendor_id": str(uuid.uuid7())}, "choose_company"),
        ({"vendor_id": str(uuid.uuid7()), "company": None}, "unknown_vendor"),
    ],
)
def test_a_contract_that_makes_no_sense_is_refused(
    office: Office, change: dict[str, Any], code: str
) -> None:
    body = refused(office.post("", contract(**change)), 422, "request.invalid")
    assert [one["code"] for one in body["errors"]] == [code]


def test_a_vendor_can_be_chosen_and_the_paper_opened(office: Office) -> None:
    town = office.town
    accountant = town.person(BIMAL, office.id, "accountant")
    url = f"/api/v1/societies/{office.id}"
    headers = {"Authorization": f"Bearer {accountant.token}", "Idempotency-Key": uuid.uuid4().hex}
    made = accountant.client.post(f"{url}/vendors", json={"name": "Bright"}, headers=headers)
    vendor = ok(made).json()["id"]
    choices = ok(office.secretary.inside(office.id, "GET", "/maintenance-contract-vendors")).json()
    assert choices["items"] == [{"id": vendor, "name": "Bright"}]
    mine = {"Authorization": f"Bearer {office.secretary.token}"}
    file = send_file(office.secretary.client, url, PDF, "lift.pdf", headers=mine)
    one = office.add(vendor_id=vendor, company=None, file_id=file)
    assert (one["company_name"], one["file_name"]) == ("Bright", "lift.pdf")
    # The accountant reads the register and its papers, and changes nothing.
    path = f"{office.path}/{one['id']}"
    link = ok(accountant.inside(office.id, "POST", f"{path}/link")).json()["url"]
    assert accountant.client.get(link).content == PDF
    refused(office.post("", contract(), by=accountant), 403, "access.denied")
    bare = office.add()
    missing = office.secretary.inside(office.id, "POST", f"{office.path}/{bare['id']}/link")
    refused(missing, 404, "resource.not_found")


def test_residents_and_guards_do_not_see_the_register(office: Office) -> None:
    office.add()
    for phone, roles in ((BIMAL, ()), (CHITRA, ("security_guard",)), (DEVAN, ("society_staff",))):
        person = office.town.person(phone, office.id, *roles)
        refused(person.inside(office.id, "GET", office.path), 403, "access.denied")


def test_what_was_done_is_written_down(office: Office) -> None:
    one = office.add()
    ok(office.close(ok(office.renew(one)).json()))
    done = [what for what in office.town.audited(office.id) if what.startswith("assets.")]
    assert done == ["assets.contract.added", "assets.contract.renewed", "assets.contract.closed"]
    refused(office.close(ok(office.close(one)).json()), 409, "assets.contract_not_open")
