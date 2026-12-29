"""People in the society's register: contacts, logins, duplicates, and acting for others."""

import uuid
from typing import Any

import pytest

from tests.town import ASHA, BIMAL, CHITRA, DEVAN, WHY, Resident, Town, ok, refused


def add_party(who: Resident, society: uuid.UUID, name: str, *phones: str, **extra: Any) -> Any:
    contacts = [{"kind": "phone", "value": phone} for phone in phones]
    body = {"display_name": name, "contacts": contacts, **extra}
    return ok(who.inside(society, "POST", "/parties", body)).json()


def give_login(who: Resident, society: uuid.UUID, party: Any, person: Resident) -> None:
    """The office invites somebody from the register, and the person accepts."""
    contact = party["contacts"][0]["id"]
    ok(who.inside(society, "POST", f"/contact-points/{contact}/invite"))
    ok(person.accept(person.offers()[0]["id"]))


def test_people_are_found_by_name_and_corrected(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    party = add_party(asha, society, "Devan Rao", DEVAN)
    add_party(asha, society, "Acme Homes", kind="organisation")
    names = ok(asha.inside(society, "GET", "/parties")).json()["items"]
    assert [item["display_name"] for item in names] == ["Acme Homes", "Devan Rao"]
    found = ok(asha.inside(society, "GET", "/parties?q=rao")).json()["items"]
    assert [item["id"] for item in found] == [party["id"]]
    first = ok(asha.inside(society, "GET", "/parties?limit=1")).json()
    second = ok(asha.inside(society, "GET", f"/parties?cursor={first['next_cursor']}")).json()
    assert [item["display_name"] for item in second["items"]] == ["Devan Rao"]

    path = f"/parties/{party['id']}"
    change = {"version": 1, "kind": "person", "display_name": "Devan R"}
    assert ok(asha.inside(society, "PUT", path, change)).json()["display_name"] == "Devan R"
    refused(asha.inside(society, "PUT", path, change), 409, "resource.changed")


def test_a_contact_is_private_until_the_person_shares_it(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    chair = town.person(CHITRA, society, "chairman")
    devan = town.person(DEVAN)
    party = add_party(asha, society, "Devan", DEVAN)
    path = f"/parties/{party['id']}"
    (seen,) = ok(chair.inside(society, "GET", path)).json()["contacts"]
    assert (seen["value"], seen["visibility"], seen["hint"]) == (None, "private", "••••••0004")
    refused(
        chair.inside(society, "POST", f"/contact-points/{seen['id']}/reveal"), 403, "access.denied"
    )
    # The office may look, and the look is recorded.
    shown = ok(asha.inside(society, "POST", f"/contact-points/{seen['id']}/reveal")).json()
    assert shown["value"] == f"+91{DEVAN}"
    assert town.audited(society)[-1] == "people.contact.revealed"

    give_login(asha, society, party, devan)
    own = ok(devan.inside(society, "GET", "/my-record")).json()
    assert own["contacts"][0]["value"] == f"+91{DEVAN}"
    ok(
        devan.inside(
            society, "PUT", f"/my-contact-points/{seen['id']}", {"visibility": "committee"}
        )
    )
    assert ok(chair.inside(society, "GET", path)).json()["contacts"][0]["value"] == f"+91{DEVAN}"
    # Nobody else decides that, not even the office.
    refused(
        asha.inside(society, "PUT", f"/my-contact-points/{seen['id']}", {"visibility": "private"}),
        404,
        "resource.not_found",
    )


def test_contacts_are_checked_added_once_and_removed(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    party = add_party(asha, society, "Devan", DEVAN)
    path = f"/parties/{party['id']}/contact-points"
    bad = asha.inside(society, "POST", path, {"kind": "phone", "value": "12345"})
    refused(bad, 422, "request.invalid")
    assert bad.json()["errors"][0]["code"] == "phone_invalid"
    again = asha.inside(society, "POST", path, {"kind": "phone", "value": f"+91 {DEVAN}"})
    refused(again, 409, "people.contact_known")
    contact = party["contacts"][0]["id"]
    ok(asha.inside(society, "POST", f"/contact-points/{contact}/remove"))
    refused(
        asha.inside(society, "POST", f"/contact-points/{contact}/reveal"), 404, "resource.not_found"
    )
    # A family may share one number.
    add_party(asha, society, "Devan's mother", DEVAN)
    ok(asha.inside(society, "POST", path, {"kind": "phone", "value": DEVAN}))


def test_accepting_an_invitation_links_the_person_to_the_register(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    devan = town.person(DEVAN)
    party = add_party(asha, society, "Devan", DEVAN)
    assert not party["signs_in"]
    give_login(asha, society, party, devan)
    assert ok(asha.inside(society, "GET", f"/parties/{party['id']}")).json()["signs_in"]
    assert ok(devan.inside(society, "GET", "/my-record")).json()["party"]["id"] == party["id"]
    # The administrator is a member of the register too, once invited. Nobody is linked twice.
    own = add_party(asha, society, "Asha", ASHA)
    give_login(asha, society, own, asha)
    assert ok(asha.inside(society, "GET", "/my-record")).json()["party"]["id"] == own["id"]
    double = add_party(asha, society, "Asha again", ASHA)
    contact = double["contacts"][0]["id"]
    ok(asha.inside(society, "POST", f"/contact-points/{contact}/invite"))
    refused(asha.accept(asha.offers()[0]["id"]), 409, "people.already_linked")


def test_a_login_that_went_to_a_stranger_can_be_given_to_the_right_person(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    stranger, devan = town.person(BIMAL), town.person(DEVAN)
    party = add_party(asha, society, "Devan", BIMAL)
    give_login(asha, society, party, stranger)
    path = f"/parties/{party['id']}/contact-points"
    added = ok(asha.inside(society, "POST", path, {"kind": "phone", "value": DEVAN})).json()
    ok(asha.inside(society, "POST", f"/contact-points/{added['contacts'][1]['id']}/invite"))
    refused(devan.accept(devan.offers()[0]["id"]), 409, "people.already_linked")
    members = ok(asha.inside(society, "GET", "/memberships")).json()["items"]
    wrong = next(member["id"] for member in members if member["display_name"] == "Devan")
    ok(asha.inside(society, "POST", f"/memberships/{wrong}/end", WHY))
    ok(devan.accept(devan.offers()[0]["id"]))
    assert ok(devan.inside(society, "GET", "/my-record")).json()["party"]["id"] == party["id"]


def test_two_records_of_one_person_are_joined(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    devan = town.person(DEVAN)
    first = add_party(asha, society, "Devan", DEVAN)
    second = add_party(asha, society, "D. Rao", DEVAN, BIMAL)
    give_login(asha, society, first, devan)
    body = {"into": second["id"], **WHY}
    merged = ok(asha.inside(society, "POST", f"/parties/{first['id']}/merge", body)).json()
    assert (len(merged["contacts"]), merged["signs_in"]) == (2, True)
    old = ok(asha.inside(society, "GET", f"/parties/{first['id']}")).json()
    assert old["merged_into"] == second["id"]
    assert len(ok(asha.inside(society, "GET", "/parties")).json()["items"]) == 1
    assert ok(devan.inside(society, "GET", "/my-record")).json()["party"]["id"] == second["id"]
    refused(
        asha.inside(society, "POST", f"/parties/{first['id']}/merge", body), 409, "people.merged"
    )


def test_a_document_is_noted_without_its_number(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    secretary = town.person(BIMAL, society, "secretary")
    treasurer = town.person(CHITRA, society, "treasurer")
    path = f"/parties/{add_party(asha, society, 'Devan')['id']}"
    body = {"kind": "pan", "last_four": "234f"}
    refused(asha.inside(society, "POST", f"{path}/identity-documents", body), 403, "access.denied")
    seen = ok(secretary.inside(society, "POST", f"{path}/identity-documents", body)).json()
    assert seen["documents"][0]["last_four"] == "234F"
    assert ok(treasurer.inside(society, "GET", path)).json()["documents"] == []
    for bad in ({"kind": "aadhaar", "last_four": "1234"}, {"kind": "pan", "last_four": "AAAPL1"}):
        refused(
            secretary.inside(society, "POST", f"{path}/identity-documents", bad),
            422,
            "request.invalid",
        )


@pytest.fixture
def firm(town: Town) -> tuple[uuid.UUID, Resident, dict[str, Any]]:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    company = add_party(asha, society, "Acme Homes", kind="organisation")
    signatory = add_party(asha, society, "Devan", DEVAN)
    body = {
        "representative_id": signatory["id"],
        "represented_id": company["id"],
        "basis": "company_signatory",
        "powers": ["manage_household"],
        "document": "Board resolution of 2 January 2027",
        "valid_from": "2027-01-02",
    }
    return society, asha, body


def test_a_second_person_confirms_who_may_act_for_whom(
    town: Town, firm: tuple[uuid.UUID, Resident, dict[str, Any]]
) -> None:
    society, asha, body = firm
    secretary = town.person(BIMAL, society, "secretary")
    row = ok(asha.inside(society, "POST", "/representations", body)).json()
    assert (row["status"], row["represented"]["display_name"]) == ("proposed", "Acme Homes")
    path = f"/representations/{row['id']}"
    refused(asha.inside(society, "POST", f"{path}/approve", WHY), 403, "access.denied")
    town.second_factor(secretary.session_id, fresh=False)
    refused(secretary.inside(society, "POST", f"{path}/approve", WHY), 401, "auth.step_up_needed")
    town.second_factor(secretary.session_id, fresh=True)
    approved = ok(secretary.inside(society, "POST", f"{path}/approve", WHY)).json()
    assert approved["status"] == "active"
    refused(
        secretary.inside(society, "POST", f"{path}/reject", WHY),
        409,
        "people.representation_not_open",
    )
    assert ok(asha.inside(society, "POST", f"{path}/end", WHY)).json()["status"] == "ended"
    listed = ok(secretary.inside(society, "GET", "/representations")).json()["items"]
    assert [item["id"] for item in listed] == [row["id"]]


def test_an_impossible_representation_is_refused(
    firm: tuple[uuid.UUID, Resident, dict[str, Any]],
) -> None:
    society, asha, body = firm
    wrong: list[dict[str, Any]] = [
        {"represented_id": body["representative_id"]},
        {"valid_until": "2027-01-01"},
        {"powers": []},
        {"powers": ["sell_the_flat"]},
    ]
    for bad in wrong:
        refused(
            asha.inside(society, "POST", "/representations", {**body, **bad}),
            422,
            "request.invalid",
        )
