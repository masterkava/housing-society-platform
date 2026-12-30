"""Owners, residents, members, parking, and what follows from them for each person."""

import uuid
from collections.abc import Sequence
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import insert, select
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.exc import IntegrityError

from app.modules.audit.infrastructure.tables import AuditRecord
from app.modules.property.domain.register import Share, SharesWrong, check_shares
from app.modules.property.infrastructure.tables import OwnershipShare, OwnershipTenure
from tests.conftest import FakeAccess, context_for
from tests.test_people import add_party, give_login
from tests.test_society import add_units
from tests.town import ASHA, BIMAL, CHITRA, DEVAN, WHY, Resident, Town, ok, refused

EVA = "9000000005"
TODAY = "2027-01-15"


class Office:
    """A society with an administrator, a secretary and some flats."""

    def __init__(self, town: Town, status: str = "active") -> None:
        self.town = town
        self.society = town.society(status=status)
        self.admin = town.person(ASHA, self.society, "society_admin")
        self.secretary = town.person(CHITRA, self.society, "secretary")

    def flat(self, label: str = "A-101") -> str:
        unit = ok(add_units(self.admin, self.society, label)).json()["items"][0]
        return str(unit["id"])

    def party(self, name: str, *phones: str) -> Any:
        return add_party(self.admin, self.society, name, *phones)

    def with_login(self, name: str, phone: str) -> tuple[Any, Resident]:
        party, person = self.party(name, phone), self.town.person(phone)
        give_login(self.admin, self.society, party, person)
        return party, person

    def post(self, path: str, body: Any = None, who: Resident | None = None) -> Any:
        return (who or self.admin).inside(self.society, "POST", path, body)

    def get(self, path: str, who: Resident | None = None) -> Any:
        return ok((who or self.admin).inside(self.society, "GET", path)).json()

    def own(self, unit: str, *owners: Any, since: str | None = "2020-01-01") -> Any:
        body = {
            "owners": [{"party_id": owner["id"]} for owner in owners],
            "primary_party_id": owners[0]["id"],
            "since": since,
            "basis": "resale",
        }
        return self.post(f"/units/{unit}/ownership", body)

    def move_in(self, unit: str, head: Any, kind: str = "let", **extra: Any) -> str:
        """Returns the id of the occupancy."""
        body = {"kind": kind, "primary_party_id": head["id"], "since": "2026-01-01", **extra}
        view = ok(self.post(f"/units/{unit}/occupancies", body)).json()
        return str(view["occupancies"][0]["id"])

    def homes(self, who: Resident) -> list[Any]:
        return list(self.get("/homes", who)["items"])


@pytest.fixture
def office(town: Town) -> Office:
    return Office(town)


def names(people: Sequence[Any]) -> list[str]:
    return [one["display_name"] for one in people]


# Ownership


def test_shares_make_exactly_one_whole() -> None:
    a, b, c = (uuid.uuid7() for _ in range(3))
    assert check_shares([Share(a, 1, 3), Share(b, 1, 3), Share(c, 1, 3)])
    assert not check_shares([Share(a), Share(b)])
    for wrong in ([Share(a, 1, 3), Share(b, 1, 3)], [Share(a, 1, 1), Share(b)]):
        with pytest.raises(SharesWrong):
            check_shares(wrong)


def test_three_equal_owners_are_exact_thirds(office: Office) -> None:
    unit = office.flat()
    owners = [office.party(name) for name in ("Ila", "Jay", "Kim")]
    body: dict[str, Any] = {
        "owners": [{"party_id": o["id"], "numerator": 1, "denominator": 3} for o in owners],
        "primary_party_id": owners[0]["id"],
        "since": "2020-01-01",
        "basis": "inheritance",
    }
    view = ok(office.post(f"/units/{unit}/ownership", body)).json()
    found = view["ownership"][0]["owners"]
    assert [(o["display_name"], o["numerator"], o["denominator"]) for o in found] == [
        ("Ila", 1, 3),
        ("Jay", 1, 3),
        ("Kim", 1, 3),
    ]
    body["owners"][0]["denominator"] = 2
    body["since"] = "2021-01-01"
    wrong = office.post(f"/units/{unit}/ownership", body)
    refused(wrong, 422, "request.invalid")
    assert wrong.json()["errors"][0]["code"] == "shares_total"


def test_the_database_refuses_shares_that_do_not_add_up(office: Office) -> None:
    """Also when the application is wrong."""
    unit, party = uuid.UUID(office.flat()), uuid.UUID(office.party("Ila")["id"])
    tenure = uuid.uuid7()
    with (
        pytest.raises(IntegrityError),
        office.town.app_db.society_transaction(context_for(office.society), FakeAccess()) as uow,
    ):
        uow.session.execute(
            insert(OwnershipTenure).values(
                id=tenure,
                society_id=office.society,
                unit_id=unit,
                basis="resale",
                shares_stated=True,
                primary_party_id=party,
                period=Range(None, None),
                created_at=office.town.clock.now(),
            )
        )
        uow.session.execute(
            insert(OwnershipShare).values(
                id=uuid.uuid7(),
                society_id=office.society,
                tenure_id=tenure,
                party_id=party,
                position=1,
                numerator=1,
                denominator=2,
            )
        )


def test_a_let_flat_is_sold_and_the_tenant_stays(office: Office) -> None:
    unit = office.flat()
    old, seller = office.with_login("Old owner", BIMAL)
    new, buyer = office.with_login("New owner", DEVAN)
    ok(office.own(unit, old, since=None))
    home = office.move_in(unit, office.party("Tenant"))
    assert len(office.homes(seller)) == 1
    view = ok(office.own(unit, new, since=TODAY)).json()
    assert [names(one["owners"]) for one in view["ownership"]] == [["New owner"], ["Old owner"]]
    assert view["ownership"][1]["until"] == TODAY
    assert [(o["id"], o["until"]) for o in view["occupancies"]] == [(home, None)]
    # Access moves with the flat, at once.
    assert office.homes(seller) == []
    (seen,) = office.homes(buyer)
    assert seen["let_to"]["resident"]["display_name"] == "Tenant"
    assert seen["household"] is None
    # The buyer does not learn who owned it before.
    assert "Old owner" not in str(seen)
    refused(office.own(unit, old, since="2026-06-01"), 409, "property.later_record")
    refused(office.own(unit, old, since=None), 422, "request.invalid")


def test_a_wrong_entry_is_replaced_and_kept(office: Office) -> None:
    unit, wrong, right = office.flat(), office.party("Wrong"), office.party("Right")
    tenure = ok(office.own(unit, wrong)).json()["ownership"][0]["id"]
    body = {
        "owners": [{"party_id": right["id"]}],
        "primary_party_id": right["id"],
        "since": "2019-01-01",
        "basis": "gift",
        **WHY,
    }
    view = ok(office.post(f"/ownership-tenures/{tenure}/correct", body)).json()
    assert [names(one["owners"]) for one in view["ownership"]] == [["Right"]]
    refused(office.post(f"/ownership-tenures/{tenure}/correct", body), 404, "resource.not_found")
    assert office.town.audited(office.society)[-1] == "property.ownership.corrected"
    with office.town.app_db.society_transaction(context_for(office.society), FakeAccess()) as uow:
        kept = uow.session.get_one(OwnershipTenure, uuid.UUID(tenure))
        assert kept.superseded_at is not None


def test_nobody_records_their_own_rights_once_the_society_runs(town: Town) -> None:
    office = Office(town, "onboarding")
    own = office.party("Asha", ASHA)
    give_login(office.admin, office.society, own, office.admin)
    ok(office.own(office.flat("A-1"), own))
    town.set_status(office.society, "active")
    second = office.flat("A-2")
    refused(office.own(second, own), 403, "property.own_record")
    body = {"kind": "let", "primary_party_id": own["id"]}
    refused(office.post(f"/units/{second}/occupancies", body), 403, "property.own_record")


# Living there


def test_moving_out_ends_access_and_the_next_tenant_sees_nothing_of_it(office: Office) -> None:
    unit, owner = office.flat(), office.party("Owner")
    ok(office.own(unit, owner))
    first, ravi = office.with_login("Ravi", BIMAL)
    second, sara = office.with_login("Sara", DEVAN)
    home = office.move_in(unit, first)
    adult = {"display_name": "Ravi's father", "phone": "9000000008", "relationship": "parent"}
    ok(office.post(f"/occupancies/{home}/occupants", adult, ravi))
    refused(
        office.post(
            f"/units/{unit}/occupancies",
            {"kind": "let", "primary_party_id": second["id"], "since": "2026-12-01"},
        ),
        409,
        "property.household_present",
    )
    ok(office.post(f"/occupancies/{home}/end", {"on": TODAY, **WHY}))
    assert office.homes(ravi) == []
    refused(office.post(f"/occupancies/{home}/occupants", adult, ravi), 403, "access.denied")
    office.move_in(unit, second, since=TODAY)
    (seen,) = office.homes(sara)
    assert names(seen["household"]["occupants"]) == ["Sara"]
    assert "Ravi" not in str(seen)
    refused(office.post(f"/occupancies/{home}/occupants", adult, sara), 403, "access.denied")
    refused(sara.inside(office.society, "GET", f"/units/{unit}/register"), 403, "access.denied")
    refused(sara.inside(office.society, "GET", "/parties"), 403, "access.denied")
    # The office keeps both.
    history = office.get(f"/units/{unit}/register")["occupancies"]
    assert [one["primary"]["display_name"] for one in history] == ["Sara", "Ravi"]


def test_a_move_out_can_be_recorded_ahead(office: Office) -> None:
    unit = office.flat()
    party, ravi = office.with_login("Ravi", BIMAL)
    home = office.move_in(unit, party)
    ok(office.post(f"/occupancies/{home}/end", {"on": "2027-01-17", **WHY}))
    office.move_in(unit, office.party("Sara"), since="2027-01-17")
    assert len(office.homes(ravi)) == 1
    office.town.clock.advance(timedelta(days=2))
    ravi = office.town.person(BIMAL)
    assert office.homes(ravi) == []


def test_the_flats_of_a_person_tell_two_of_the_same_name_apart(office: Office) -> None:
    here, there = office.flat("A-1"), office.flat("A-2")
    first, second = office.party("Kavya"), office.party("Kavya")
    ok(office.own(here, first))
    office.move_in(here, first, "owner")
    home = office.move_in(there, second)
    path = f"/party-flats?party_id={first['id']}&party_id={second['id']}"

    def seen() -> list[tuple[str, str, bool, bool]]:
        return [
            (one["party_id"], one["label"], one["owns"], one["lives_there"])
            for one in office.get(path)["items"]
        ]

    assert seen() == [(first["id"], "A-1", True, True), (second["id"], "A-2", False, True)]
    ok(office.post(f"/occupancies/{home}/end", {"on": TODAY, **WHY}))
    assert seen() == [(first["id"], "A-1", True, True)]


def test_only_an_owner_lives_there_as_owner(office: Office) -> None:
    unit, owner, other = office.flat(), office.party("Owner"), office.party("Other")
    ok(office.own(unit, owner))
    body = {"kind": "owner", "primary_party_id": other["id"], "since": "2026-01-01"}
    wrong = office.post(f"/units/{unit}/occupancies", body)
    refused(wrong, 422, "request.invalid")
    assert wrong.json()["errors"][0]["code"] == "not_an_owner"
    office.move_in(unit, owner, "owner")
    line = office.get("/register")["items"][0]
    assert (line["owners"], line["lived_in_by"], line["residents"]) == (
        ["Owner"],
        "owner",
        ["Owner"],
    )


def test_a_household_looks_after_itself(office: Office) -> None:
    unit = office.flat()
    party, owner = office.with_login("Owner", BIMAL)
    ok(office.own(unit, party))
    home = office.move_in(unit, party, "owner")
    person = {"display_name": "Meera", "relationship": "spouse"}
    ok(office.post(f"/occupancies/{home}/occupants", person, owner))
    car = {"kind": "car", "registration_number": "mh 12 ab-1234"}
    ok(office.post(f"/occupancies/{home}/vehicles", car, owner))
    refused(office.post(f"/occupancies/{home}/vehicles", car, owner), 409, "property.already_there")
    ok(owner.inside(office.society, "PUT", f"/occupancies/{home}/children", {"children_count": 2}))
    (seen,) = office.homes(owner)
    household = seen["household"]
    assert names(household["occupants"]) == ["Owner", "Meera"]
    assert household["vehicles"][0]["registration_number"] == "MH12AB1234"
    assert household["children_count"] == 2
    head, meera = household["occupants"]
    assert (head["is_me"], meera["is_me"]) == (True, False)
    refused(
        office.post(f"/occupants/{head['occupant_id']}/end", who=owner),
        409,
        "property.primary_stays",
    )
    ok(office.post(f"/occupants/{meera['occupant_id']}/end", who=owner))
    ok(office.post(f"/vehicles/{household['vehicles'][0]['id']}/end", who=owner))
    (seen,) = office.homes(owner)
    assert names(seen["household"]["occupants"]) == ["Owner"]
    assert seen["household"]["vehicles"] == []
    # A resident cannot find out who is in the register by trying ids.
    stranger = {"party_id": office.party("Stranger")["id"], "relationship": "other"}
    refused(office.post(f"/occupancies/{home}/occupants", stranger, owner), 403, "access.denied")


def test_an_owner_lets_the_tenant_register_vehicles(office: Office) -> None:
    unit = office.flat()
    owner_party, owner = office.with_login("Owner", BIMAL)
    tenant_party, tenant = office.with_login("Tenant", DEVAN)
    wife_party, wife = office.with_login("Wife", EVA)
    ok(office.own(unit, owner_party))
    others = [{"party_id": wife_party["id"], "relationship": "spouse"}]
    home = office.move_in(unit, tenant_party, others=others)
    path, car = f"/occupancies/{home}/vehicles", {"kind": "car", "registration_number": "MH12AB1"}
    give = f"/occupancies/{home}/delegations"
    refused(office.post(path, car, tenant), 403, "access.denied")
    vehicles = {"party_id": tenant_party["id"], "power": "manage_vehicles"}
    # Nobody gives this to themselves.
    refused(office.post(give, vehicles, tenant), 403, "access.denied")
    household = {"party_id": tenant_party["id"], "power": "manage_household"}
    refused(office.post(give, household, owner), 403, "property.not_yours_to_give")
    ok(office.post(give, vehicles, owner))
    ok(office.post(path, car, tenant))
    # What came from the owner stays with the tenant.
    passed_on = {"party_id": wife_party["id"], "power": "manage_vehicles"}
    refused(office.post(give, passed_on, tenant), 403, "property.not_yours_to_give")
    ok(office.post(give, passed_on | {"power": "manage_household"}, tenant))
    ok(
        office.post(
            f"/occupancies/{home}/occupants",
            {"display_name": "Mother", "relationship": "parent"},
            wife,
        )
    )
    # The owner sees who the tenant is, and nothing else of the household.
    (seen,) = office.homes(owner)
    assert seen["let_to"]["resident"]["display_name"] == "Tenant"
    assert "Wife" not in str(seen)
    assert "MH12AB1" not in str(seen)
    refused(
        office.post(
            f"/occupancies/{home}/occupants",
            {"display_name": "Xavier", "relationship": "other"},
            owner,
        ),
        403,
        "access.denied",
    )
    given = seen["let_to"]["delegations"][0]["id"]
    refused(office.post(f"/delegations/{given}/end", who=tenant), 403, "access.denied")
    ok(office.post(f"/delegations/{given}/end", who=owner))
    refused(
        office.post(path, car | {"registration_number": "MH12AB2"}, tenant), 403, "access.denied"
    )


def test_a_representative_acts_for_an_owner_within_the_stated_powers(office: Office) -> None:
    unit = office.flat()
    aunt = office.party("Aunt")
    helper_party, helper = office.with_login("Helper", BIMAL)
    ok(office.own(unit, aunt))
    home = office.move_in(unit, aunt, "owner")
    body = {
        "representative_id": helper_party["id"],
        "represented_id": aunt["id"],
        "basis": "power_of_attorney",
        "powers": ["manage_household"],
        "document": "deed 12",
        "valid_from": "2026-01-01",
    }
    proposal = ok(office.post("/representations", body)).json()["id"]
    assert office.homes(helper) == []
    ok(office.post(f"/representations/{proposal}/approve", WHY, office.secretary))
    (seen,) = office.homes(helper)
    assert seen["acting_for"]["display_name"] == "Aunt"
    assert seen["may_at_home"] == ["complaints.home.create", "property.household.manage"]
    person = {"display_name": "Nurse", "relationship": "employee"}
    ok(office.post(f"/occupancies/{home}/occupants", person, helper))
    car = {"kind": "car", "registration_number": "MH12AB1"}
    refused(office.post(f"/occupancies/{home}/vehicles", car, helper), 403, "access.denied")
    ok(office.post(f"/representations/{proposal}/end", WHY))
    assert office.homes(helper) == []


def test_a_lease_is_saved_and_renewed(office: Office) -> None:
    unit = office.flat()
    home = office.move_in(unit, office.party("Tenant"))
    path = f"/occupancies/{home}/lease"
    lease = {"starts": "2026-01-01", "ends": "2026-12-01"}
    first = ok(office.admin.inside(office.society, "PUT", path, lease)).json()
    assert first["occupancies"][0]["lease"]["police_check"] == "not_started"
    renewed = lease | {"ends": "2027-11-01", "police_check": "verified", "version": 1}
    ok(office.admin.inside(office.society, "PUT", path, renewed))
    refused(office.admin.inside(office.society, "PUT", path, renewed), 409, "resource.changed")


def test_a_joined_record_keeps_its_flat(office: Office) -> None:
    unit = office.flat()
    double = office.party("Devan R")
    ok(office.own(unit, double))
    party, devan = office.with_login("Devan Rao", DEVAN)
    assert office.homes(devan) == []
    ok(office.post(f"/parties/{double['id']}/merge", {"into": party["id"], **WHY}))
    (seen,) = office.homes(devan)
    assert names(seen["ownership"]["owners"]) == ["Devan Rao"]


# Members, certificates and parking


def test_members_and_certificates_keep_the_order_of_the_holders(office: Office) -> None:
    unit = office.flat()
    first, second = office.party("First"), office.party("Second")
    path = f"/units/{unit}/members"
    member = {"party_id": second["id"], "member_class": "joint", "register_number": "7"}
    refused(office.post(path, member), 403, "access.denied")
    ok(office.post(path, member | {"holder_order": 2}, office.secretary))
    main = member | {"party_id": first["id"], "member_class": "member"}
    ok(office.post(path, main, office.secretary))
    refused(office.post(path, main, office.secretary), 409, "property.holder_order_taken")
    listed = office.get("/member-records")["items"]
    assert [(m["party"]["display_name"], m["unit_label"]) for m in listed] == [
        ("First", "A-101"),
        ("Second", "A-101"),
    ]
    certificate = {
        "number": "12",
        "shares": 10,
        "first_share": 111,
        "last_share": 120,
        "holders": [second["id"], first["id"]],
    }
    issue = f"/units/{unit}/share-certificates"
    view = ok(office.post(issue, certificate, office.secretary)).json()
    assert names(view["certificates"][0]["holders"]) == ["Second", "First"]
    refused(office.post(issue, certificate, office.secretary), 409, "property.certificate_known")
    wrong = certificate | {"number": "13", "last_share": 125}
    refused(office.post(issue, wrong, office.secretary), 422, "request.invalid")
    end = {"on": TODAY, "ended_as": "transferred", **WHY}
    ok(
        office.post(
            f"/share-certificates/{view['certificates'][0]['id']}/end", end, office.secretary
        )
    )
    ok(office.post(issue, certificate | {"since": TODAY}, office.secretary))
    ok(
        office.post(
            f"/member-records/{listed[0]['id']}/end", {"on": TODAY, **WHY}, office.secretary
        )
    )
    assert len(office.get("/member-records")["items"]) == 1
    # The printed register keeps who left, and names every certificate, also those that ended.
    register = office.get("/member-register")["items"]
    assert [(m["party"]["display_name"], m["until"]) for m in register] == [
        ("First", TODAY),
        ("Second", None),
    ]
    for one in register:
        held = [(c["number"], c["shares"], c["ended_as"]) for c in one["certificates"]]
        assert held == [("12", 10, "transferred"), ("12", 10, None)]
    # The list of members is of one day.
    for day, expected in (("2027-01-14", ["First", "Second"]), (TODAY, ["Second"])):
        found = office.get(f"/member-list?as_of={day}")
        assert [m["party"]["display_name"] for m in found["items"]] == expected
    # The accountant sees the flats and not the member register.
    accountant = office.town.person(BIMAL, office.society, "accountant")
    assert office.get(f"/units/{unit}/register", accountant)["members"] == []
    for path in ("/member-register", "/member-list?as_of=2027-01-15"):
        refused(accountant.inside(office.society, "GET", path), 403, "access.denied")


def test_a_parking_place_goes_to_one_flat_at_a_time(office: Office) -> None:
    one, two = office.flat("A-1"), office.flat("A-2")
    party, owner = office.with_login("Owner", BIMAL)
    ok(office.own(one, party))
    slots = {"items": [{"label": "P-10"}, {"label": "P-9", "kind": "open"}]}
    ok(office.post("/parking-slots", slots))
    refused(office.post("/parking-slots", slots), 409, "property.slot_known")
    listed = office.get("/parking-slots")["items"]
    assert [slot["label"] for slot in listed] == ["P-9", "P-10"]
    path = f"/parking-slots/{listed[0]['id']}"
    refused(office.post(f"{path}/release", {"on": TODAY, **WHY}), 409, "property.slot_free")
    ok(office.post(f"{path}/allot", {"unit_id": one, "since": "2026-01-01"}))
    refused(
        office.post(f"{path}/allot", {"unit_id": two, "since": TODAY}), 409, "property.slot_taken"
    )
    refused(office.post(f"{path}/remove"), 409, "property.slot_taken")
    assert office.homes(owner)[0]["parking"] == ["P-9"]
    ok(office.post(f"{path}/release", {"on": TODAY, **WHY}))
    ok(office.post(f"{path}/allot", {"unit_id": two, "since": TODAY}))
    assert office.get("/parking-slots")["items"][0]["unit_label"] == "A-2"
    refused(office.post(f"/units/{two}/remove", WHY), 409, "property.unit_in_use")
    empty = office.flat("A-3")
    ok(office.post(f"/units/{empty}/remove", WHY))
    assert [u["label"] for u in office.get("/register")["items"]] == ["A-1", "A-2"]


def test_the_society_confirms_each_part(office: Office) -> None:
    ok(office.own(office.flat(), office.party("Owner")))
    refused(office.post("/register-confirmations", {"part": "owners"}), 403, "access.denied")
    ok(office.post("/register-confirmations", {"part": "owners"}, office.secretary))
    parts = {one["part"]: one for one in office.get("/register-confirmations")["items"]}
    assert (parts["owners"]["records"], parts["owners"]["records_now"]) == (1, 1)
    assert parts["members"]["confirmed_at"] is None


# Bringing the lists in


def bring_in(
    office: Office,
    *rows: dict[str, Any],
    dry_run: bool = False,
    key: str = "key-00000001",
    **more: Any,
) -> Any:
    who = office.admin
    return who.client.post(
        f"/api/v1/societies/{office.society}/register-imports",
        json={"dry_run": dry_run, "rows": list(rows), **more},
        headers={"Authorization": f"Bearer {who.token}", "Idempotency-Key": key},
    )


def owner(flat: str, name: str, **extra: Any) -> dict[str, Any]:
    return {"flat": flat, "part": "owner", "name": name, **extra}


def test_a_list_is_tried_and_then_saved_once(office: Office) -> None:
    member = {"register_number": "1", "share": "1/2"}
    rows = [
        owner(
            "A-101",
            "Ila Shah",
            building="A",
            floor="1",
            phone=BIMAL,
            lives_here=True,
            certificate_number="5",
            certificate_shares=10,
            **member,
        ),
        owner("A-101", "Jay Shah", building="A", **member),
        {"flat": "A-101", "building": "A", "part": "family", "name": "Kim Shah"},
        owner("A-102", "Ila Shah", building="A", phone=BIMAL),
        {"flat": "A-102", "building": "A", "part": "tenant", "name": "Lee", "since": "2026-05-01"},
        owner("A-103", "Mia", building="A"),
    ]
    tried = ok(bring_in(office, *rows, dry_run=True)).json()
    assert not tried["saved"]
    assert office.get("/register")["items"] == []
    assert names(office.get("/parties")["items"]) == ["Somebody"]  # the secretary
    saved = ok(bring_in(office, *rows, key="key-00000002")).json()
    assert saved == {**tried, "saved": True}
    assert saved == {
        "saved": True,
        "flats": 3,
        "people": 5,
        "owners": 4,
        "members": 2,
        "certificates": 1,
        "let_flats": 1,
        "owner_occupied_flats": 1,
        "empty_flats": 1,
        "areas": 0,
        "flats_owing": 0,
        "owed": "0.00",
        "interest_owed": "0.00",
        "flats_in_advance": 0,
        "paid_in_advance": "0.00",
        "new_buildings": ["A"],
    }
    assert bring_in(office, *rows, key="key-00000002").json() == saved
    lines = office.get("/register")["items"]
    assert [(line["label"], line["owners"], line["residents"]) for line in lines] == [
        ("A-101", ["Ila Shah", "Jay Shah"], ["Ila Shah"]),
        ("A-102", ["Ila Shah"], ["Lee"]),
        ("A-103", ["Mia"], []),
    ]
    view = office.get(f"/units/{lines[0]['unit_id']}/register")
    assert names(view["certificates"][0]["holders"]) == ["Ila Shah", "Jay Shah"]
    assert [m["member_class"] for m in view["members"]] == ["member", "joint"]
    # A second list does not overwrite what is there.
    again = bring_in(office, *rows, key="key-00000003")
    refused(again, 422, "request.invalid")
    assert {error["code"] for error in again.json()["errors"]} == {"flat_has_records"}


def test_a_list_brings_areas_and_counts_what_is_owed(office: Office) -> None:
    known = office.flat("A-3")
    measured = {"kind": "carpet", "value": "500", "source": "Agreement", "valid_from": "2026-01-01"}
    ok(office.post(f"/units/{known}/measurements", measured))
    rows = [
        owner("A-1", "Ila", area="612.5", arrears="1000", arrears_interest="50.25"),
        # The same figures again, because the list has a line for each person.
        owner("A-1", "Jay", area="612.50", arrears="1000.00"),
        owner("A-2", "Kim", area="700", advance="20"),
        owner("A-3", "Mia", area="500"),
    ]
    no_kind = bring_in(office, *rows)
    assert [(e["field"], e["code"]) for e in no_kind.json()["errors"]] == [
        ("body.area_kind", "area_kind_needed")
    ]
    found = ok(bring_in(office, *rows, area_kind="carpet")).json()
    assert {name: found[name] for name in ("areas", "flats_owing", "flats_in_advance")} == {
        "areas": 3,
        "flats_owing": 1,
        "flats_in_advance": 1,
    }
    assert [found[name] for name in ("owed", "interest_owed", "paid_in_advance")] == [
        "1000.00",
        "50.25",
        "20.00",
    ]
    unit = office.get("/register")["items"][0]["unit_id"]
    (area,) = office.get(f"/units/{unit}")["measurements"]
    assert (area["kind"], area["value"], area["valid_from"]) == ("carpet", "612.5", None)
    assert len(office.get(f"/units/{known}")["measurements"]) == 1


def test_figures_of_one_flat_that_contradict_each_other(office: Office) -> None:
    known = office.flat("A-3")
    measured = {"kind": "carpet", "value": "500", "source": "Agreement", "valid_from": "2026-01-01"}
    ok(office.post(f"/units/{known}/measurements", measured))
    differing = [
        owner("A-1", "Ila", area="600", arrears="1000"),
        owner("A-1", "Jay", area="610", arrears="1001"),
    ]
    response = bring_in(office, *differing, area_kind="carpet")
    assert [(e["field"], e["code"]) for e in response.json()["errors"]] == [
        ("body.rows.1.area", "flat_figures_differ"),
        ("body.rows.1.arrears", "flat_figures_differ"),
    ]
    other = bring_in(office, owner("A-3", "Mia", area="501"), area_kind="carpet")
    assert [(e["field"], e["code"]) for e in other.json()["errors"]] == [
        ("body.rows.0.area", "area_known")
    ]


def test_every_problem_in_a_list_names_its_row(office: Office) -> None:
    bad_number = bring_in(office, owner("A-1", "Ila"), owner("A-2", "Jay", phone="123"))
    refused(bad_number, 422, "request.invalid")
    assert [error["field"] for error in bad_number.json()["errors"]] == ["body.rows.1.phone"]
    response = bring_in(
        office,
        owner("A-1", "Ila", share="1/3"),
        owner("A-1", "Jay", share="1/3"),
        {"flat": "A-2", "part": "tenant", "name": "Lee"},
        owner("A-3", "Kim", building="B"),
        owner("A-3", "Mia", building="C"),
        owner("A-4", "Nia"),
        {"flat": "A-4", "part": "family", "name": "Om"},
        owner("A-5", "Pia", certificate_number="1"),
        owner("A-6", "Qi", member_class="member"),
    )
    refused(response, 422, "request.invalid")
    found = [(error["field"], error["code"]) for error in response.json()["errors"]]
    assert found == [
        ("body.rows.0.share", "shares_total"),
        ("body.rows.1.share", "shares_total"),
        ("body.rows.2.part", "owner_missing"),
        ("body.rows.4.building", "building_differs"),
        ("body.rows.6.part", "nobody_lives_here"),
        ("body.rows.7.certificate_number", "members_missing"),
        ("body.rows.8.register_number", "number_missing"),
    ]
    assert office.get("/register")["items"] == []


def test_a_flat_that_fails_late_is_named_too(office: Office) -> None:
    certificate = {"register_number": "1", "certificate_number": "5", "certificate_shares": 10}
    response = bring_in(
        office, owner("A-1", "Ila", **certificate), owner("A-2", "Jay", **certificate)
    )
    assert [(e["field"], e["code"]) for e in response.json()["errors"]] == [
        ("body.rows.1.flat", "property.certificate_known")
    ]
    twice = bring_in(office, owner("A-1", "Ila"), owner("A-1", "ila"))
    assert [(e["field"], e["code"]) for e in twice.json()["errors"]] == [
        ("body.rows.1.name", "person_twice")
    ]


def test_the_log_names_the_flat_and_no_people(office: Office) -> None:
    unit = office.flat()
    ok(office.own(unit, office.party("Very Secret")))
    with office.town.app_db.society_transaction(context_for(office.society), FakeAccess()) as uow:
        rows = uow.session.scalars(
            select(AuditRecord).where(AuditRecord.object_id == uuid.UUID(unit))
        ).all()
        assert "property.ownership.recorded" in {row.action for row in rows}
        assert "Secret" not in str([row.changes for row in rows])
