"""The society's details, its buildings and its flats."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from typing import Any

import pytest

from app.modules.platform.public import MemberClass, OrganisationType, latest_profile
from app.modules.society.domain.structure import NodeKind, may_contain
from app.shared.dates import india_date
from app.shared.labels import sort_key
from app.shared.pagination import InvalidCursor, decode_key_cursor, encode_key_cursor
from tests.town import ASHA, BIMAL, CHITRA, WHY, Resident, Town, ok, refused


def add_node(who: Resident, society: uuid.UUID, kind: str, name: str, parent: str | None = None):  # type: ignore[no-untyped-def]
    body = {"kind": kind, "name": name, "parent_id": parent}
    return who.inside(society, "POST", "/structure-nodes", body)


def add_units(who: Resident, society: uuid.UUID, *labels: str, node: str | None = None) -> Any:
    items = [{"label": label, "node_id": node} for label in labels]
    return who.inside(society, "POST", "/units", {"items": items})


def labels(who: Resident, society: uuid.UUID, query: str = "") -> list[str]:
    response = ok(who.inside(society, "GET", f"/units?limit=100{query}"))
    return [unit["label"] for unit in response.json()["items"]]


def test_labels_sort_as_people_expect() -> None:
    assert sorted(["A-10", "a-2", "B-1", "A-1"], key=sort_key) == ["A-1", "a-2", "A-10", "B-1"]
    assert sort_key(" a - 101 ") == sort_key("A - 101")


def test_the_legal_date_is_the_date_in_india() -> None:
    assert india_date(datetime(2027, 1, 15, 18, 29, tzinfo=UTC)) == date(2027, 1, 15)
    assert india_date(datetime(2027, 1, 15, 18, 30, tzinfo=UTC)) == date(2027, 1, 16)


def test_a_key_cursor_is_read_back_and_others_are_refused() -> None:
    key, row = "a-00000101", uuid.uuid7()
    assert decode_key_cursor(encode_key_cursor(key, row)) == (key, row)
    for bad in ("x", "nonsense!", "AAAA"):
        with pytest.raises(InvalidCursor):
            decode_key_cursor(bad)


def test_a_wing_holds_nothing_and_a_phase_holds_everything() -> None:
    kinds = list(NodeKind)
    inside = {parent: {child for child in kinds if may_contain(parent, child)} for parent in kinds}
    assert inside == {
        NodeKind.PHASE: {NodeKind.TOWER, NodeKind.BUILDING, NodeKind.WING},
        NodeKind.TOWER: {NodeKind.WING},
        NodeKind.BUILDING: {NodeKind.WING},
        NodeKind.WING: set(),
    }


def test_the_legal_defaults_follow_state_and_kind() -> None:
    cooperative = OrganisationType.COOPERATIVE_HOUSING_SOCIETY
    maharashtra = latest_profile("MH", cooperative)
    assert maharashtra.issues_share_certificates
    assert MemberClass.PROVISIONAL in maharashtra.member_classes
    assert not maharashtra.confirmed_by_lawyer
    assert latest_profile("KA", cooperative).key == "general"
    assert latest_profile("MH", OrganisationType.TOWNSHIP).key == "general"


# Details of the society


def test_the_details_are_saved_and_a_stale_change_is_refused(town: Town) -> None:
    society = town.society("Green Park")
    asha = town.person(ASHA, society, "society_admin")
    empty = ok(asha.inside(society, "GET", "/profile")).json()
    assert (empty["name"], empty["details"]) == ("Green Park", None)
    assert empty["jurisdiction"]["key"] == "maharashtra_cooperative"

    body = {"legal_name": "Green Park CHS Ltd", "pan": "aaaag1234c", "pin_code": "400001"}
    saved = ok(asha.inside(society, "PUT", "/profile", body)).json()["details"]
    assert (saved["version"], saved["pan"]) == (1, "AAAAG1234C")
    assert saved["financial_year_start_month"] == 4
    refused(asha.inside(society, "PUT", "/profile", body), 409, "resource.changed")

    changed = {**body, "version": 1, "gstin": "27AAAAG1234C1Z5"}
    assert ok(asha.inside(society, "PUT", "/profile", changed)).json()["details"]["version"] == 2
    refused(asha.inside(society, "PUT", "/profile", changed), 409, "resource.changed")
    for bad in ({"pan": "12345"}, {"pin_code": "0123"}, {"gstin": "x"}, {"legal_name": "  "}):
        refused(asha.inside(society, "PUT", "/profile", {**body, **bad}), 422, "request.invalid")


# Buildings


def test_buildings_are_nested_renamed_and_removed(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    phase = ok(add_node(asha, society, "phase", "Phase 1")).json()
    tower = ok(add_node(asha, society, "tower", "Tower A", phase["id"])).json()
    wing = ok(add_node(asha, society, "wing", "East", tower["id"])).json()
    refused(add_node(asha, society, "tower", "Tower B", wing["id"]), 422, "request.invalid")
    refused(add_node(asha, society, "tower", "tower  a", phase["id"]), 409, "society.name_taken")
    ok(add_node(asha, society, "tower", "Tower A"))  # another place
    refused(add_node(asha, society, "wing", "West", str(uuid.uuid7())), 404, "resource.not_found")

    path = f"/structure-nodes/{tower['id']}"
    change = {"version": 1, "name": "Tower One", "parent_id": None, "has_lift": True}
    moved = ok(asha.inside(society, "PUT", path, change)).json()
    assert (moved["name"], moved["parent_id"], moved["has_lift"]) == ("Tower One", None, True)
    refused(asha.inside(society, "PUT", path, change), 409, "resource.changed")
    into_itself = {**change, "version": 2, "parent_id": tower["id"]}
    refused(asha.inside(society, "PUT", path, into_itself), 422, "request.invalid")

    refused(asha.inside(society, "POST", f"{path}/remove"), 409, "society.node_not_empty")
    ok(asha.inside(society, "POST", f"/structure-nodes/{wing['id']}/remove"))
    ok(add_units(asha, society, "A-1", node=tower["id"]))
    refused(asha.inside(society, "POST", f"{path}/remove"), 409, "society.node_not_empty")
    ok(asha.inside(society, "POST", f"/structure-nodes/{phase['id']}/remove"))
    refused(add_node(asha, society, "wing", "W", phase["id"]), 409, "society.node_removed")
    listed = ok(asha.inside(society, "GET", "/structure-nodes")).json()["items"]
    assert [(node["name"], node["unit_count"]) for node in listed] == [
        ("Tower A", 0),
        ("Tower One", 1),
    ]


# Flats


def test_flats_are_added_all_or_none(town: Town) -> None:
    society, other = town.society(), town.society()
    asha = town.person(ASHA, society, "society_admin")
    ok(add_units(asha, society, "A-101", "A-102"))
    clash = add_units(asha, society, "A-103", "a-101", "A-104", "A-104")
    refused(clash, 409, "society.label_taken")
    assert [error["field"] for error in clash.json()["errors"]] == [
        "body.items.1.label",
        "body.items.2.label",
        "body.items.3.label",
    ]
    assert labels(asha, society) == ["A-101", "A-102"]
    bimal = town.person(BIMAL, other, "society_admin")
    ok(add_units(bimal, other, "A-101"))
    assert town.audited(society).count("society.unit.created") == 2


def test_two_people_cannot_add_the_same_flat_at_once(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    with ThreadPoolExecutor(4) as threads:
        answers = threads.map(lambda _: add_units(asha, society, "A-1").status_code, range(4))
    assert sorted(answers) == [201, 409, 409, 409]


def test_flats_are_listed_in_order_by_building_and_by_search(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    tower = ok(add_node(asha, society, "tower", "Tower A")).json()["id"]
    wing = ok(add_node(asha, society, "wing", "East", tower)).json()["id"]
    ok(add_units(asha, society, "A-10", "A-9", node=wing))
    ok(add_units(asha, society, "A-1", node=tower))
    ok(add_units(asha, society, "Villa 1", "100%"))
    assert labels(asha, society) == ["100%", "A-1", "A-9", "A-10", "Villa 1"]
    assert labels(asha, society, f"&node_id={tower}") == ["A-1", "A-9", "A-10"]
    assert labels(asha, society, f"&node_id={wing}") == ["A-9", "A-10"]
    assert labels(asha, society, "&q=a-1") == ["A-1", "A-10"]
    assert labels(asha, society, "&q=%25") == ["100%"]

    seen, cursor = [], ""
    while cursor is not None:
        page = ok(asha.inside(society, "GET", f"/units?limit=2{cursor}")).json()
        seen += [unit["label"] for unit in page["items"]]
        cursor = page["next_cursor"] and f"&cursor={page['next_cursor']}"
    assert seen == labels(asha, society)
    refused(asha.inside(society, "GET", "/units?cursor=x"), 422, "request.invalid")


def test_a_flat_is_corrected_and_measured(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    ok(add_units(asha, society, "A-102"))
    unit = ok(add_units(asha, society, "A-101")).json()["items"][0]
    path = f"/units/{unit['id']}"
    change = {
        "version": 1, "label": "A-101", "kind": "shop", "node_id": None, "floor_label": "Ground",
        "construction_cost": "2500000.00",
    }  # fmt: skip
    assert ok(asha.inside(society, "PUT", path, change)).json()["construction_cost"] == "2500000.00"
    refused(asha.inside(society, "PUT", path, change), 409, "resource.changed")
    taken = {**change, "version": 2, "label": "a-102"}
    refused(asha.inside(society, "PUT", path, taken), 409, "society.label_taken")

    def measure(value: str, valid_from: str) -> Any:
        body = {"kind": "carpet", "value": value, "source": "plan", "valid_from": valid_from}
        return asha.inside(society, "POST", f"{path}/measurements", body)

    def periods(response: Any) -> list[tuple[str, str, str | None]]:
        return [
            (row["value"], row["valid_from"], row["valid_until"])
            for row in ok(response).json()["measurements"]
        ]

    refused(measure("0", "2027-01-01"), 422, "request.invalid")
    assert periods(measure("650.50", "2020-01-01")) == [("650.5", "2020-01-01", None)]
    assert periods(measure("700", "2025-01-01")) == [
        ("700", "2025-01-01", None),
        ("650.5", "2020-01-01", "2025-01-01"),
    ]
    # Measuring again from an earlier day replaces what came after it.
    assert periods(measure("690", "2024-06-01")) == [
        ("690", "2024-06-01", None),
        ("650.5", "2020-01-01", "2024-06-01"),
    ]


# Who may


def test_only_the_administrator_changes_the_structure(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    bimal = town.person(BIMAL, society, "secretary")
    chitra = town.person(CHITRA, society)
    ok(add_units(asha, society, "A-1"))
    assert labels(bimal, society) == ["A-1"]
    refused(add_units(bimal, society, "A-2"), 403, "access.denied")
    refused(chitra.inside(society, "GET", "/units"), 403, "access.denied")
    refused(chitra.inside(society, "GET", "/profile"), 403, "access.denied")
    town.set_status(society, "suspended")
    refused(add_units(asha, society, "A-2"), 409, "society.suspended")
    assert labels(asha, society) == ["A-1"]


def test_a_manager_of_one_building_sees_only_that_building(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society, "society_admin")
    bimal = town.person(BIMAL, society, "secretary")
    chitra = town.person(CHITRA, society)
    towers = [ok(add_node(asha, society, "tower", name)).json()["id"] for name in ("A", "B")]
    wing = ok(add_node(asha, society, "wing", "East", towers[0])).json()["id"]
    mine = ok(add_units(asha, society, "A-1", node=wing)).json()["items"][0]["id"]
    other = ok(add_units(asha, society, "B-1", node=towers[1])).json()["items"][0]["id"]

    refused(asha.propose(society, chitra, "accountant", node_id=towers[0]), 422, "request.invalid")
    nowhere = asha.propose(society, chitra, "facility_manager", node_id=str(uuid.uuid7()))
    refused(nowhere, 404, "resource.not_found")
    proposal = ok(asha.propose(society, chitra, "facility_manager", node_id=towers[0]))
    ok(bimal.decide(society, proposal, "approve"))

    assert labels(chitra, society, f"&node_id={towers[0]}") == ["A-1"]
    assert labels(chitra, society, f"&node_id={wing}") == ["A-1"]
    ok(chitra.inside(society, "GET", f"/units/{mine}"))
    for path in (f"/units?node_id={towers[1]}", f"/units/{other}", "/units", "/structure-nodes"):
        refused(chitra.inside(society, "GET", path), 403, "access.denied")
    # The other building is another appointment, and a role for one building appoints nobody.
    ok(asha.propose(society, chitra, "facility_manager", node_id=towers[1]))
    refused(chitra.propose(society, bimal, "security_guard"), 403, "access.denied")
    ok(asha.inside(society, "POST", f"/role-assignments/{proposal.json()['id']}/end", WHY))
    refused(chitra.inside(society, "GET", f"/units/{mine}"), 403, "access.denied")
