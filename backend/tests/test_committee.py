"""Committees: proposing, agreeing, handing over, and the access that follows."""

import uuid
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.exc import IntegrityError

from app.modules.access.domain.catalogue import MEMBER_PERMISSIONS
from app.modules.committee.infrastructure.tables import OfficeHolding
from tests.conftest import FakeAccess, context_for
from tests.test_people import add_party, give_login
from tests.town import ASHA, BIMAL, CHITRA, DEVAN, WHY, Resident, Town, ok, refused

TODAY = "2027-01-15"


class Board:
    """A society, its administrator, and a committee without anybody in it."""

    def __init__(self, town: Town, status: str = "active") -> None:
        self.town = town
        self.society = town.society(status=status)
        self.admin = town.person(ASHA, self.society, "society_admin")
        body = {"starts_on": "2027-01-01", "planned_end": "2032-01-01", "basis": "election"}
        self.term = ok(self.admin.inside(self.society, "POST", "/committee-terms", body)).json()

    def someone(self, name: str, phone: str) -> tuple[Any, Resident]:
        party, person = add_party(self.admin, self.society, name, phone), self.town.person(phone)
        give_login(self.admin, self.society, party, person)
        return party, person

    def propose(self, party: Any, office: str, who: Resident | None = None, **extra: Any) -> Any:
        body = {
            "term_id": self.term["id"],
            "party_id": party["id"],
            "office": office,
            "since": TODAY,
            **WHY,
            **extra,
        }
        return (who or self.admin).inside(self.society, "POST", "/office-holdings", body)

    def holding(self, name: str, office: str) -> Any:
        records = ok(self.admin.inside(self.society, "GET", "/office-holdings")).json()
        return next(
            row
            for row in reversed(records["holdings"])
            if (row["display_name"], row["office"]) == (name, office)
        )

    def act(self, who: Resident, holding: Any, what: str, **extra: Any) -> Any:
        path = f"/office-holdings/{holding['id']}/{what}"
        return who.inside(self.society, "POST", path, {**WHY, **extra})

    def in_office(self, who: Resident) -> list[tuple[str, str]]:
        seen = ok(who.inside(self.society, "GET", "/committee")).json()
        return [(one["office"], one["display_name"]) for one in seen["holders"]]


def test_the_first_offices_of_a_new_society(town: Town) -> None:
    board = Board(town, "onboarding")
    bimal, chair = board.someone("Bimal", BIMAL)
    # A chairman without a login cannot agree to anything, so the next one starts at once too.
    chitra = add_party(board.admin, board.society, "Chitra", CHITRA)
    ok(board.propose(chitra, "treasurer"))
    ok(board.propose(bimal, "chairman"))
    assert board.holding("Bimal", "chairman")["status"] == "approved"
    assert not board.holding("Chitra", "treasurer")["signs_in"]
    assert "committee.holding.confirm" in chair.permissions(board.society)
    # From here on the chairman agrees.
    devan = add_party(board.admin, board.society, "Devan", DEVAN)
    ok(board.propose(devan, "secretary"))
    waiting = board.holding("Devan", "secretary")
    assert waiting["status"] == "proposed"
    ok(board.act(chair, waiting, "approve"))
    assert board.in_office(chair) == [
        ("chairman", "Bimal"),
        ("secretary", "Devan"),
        ("treasurer", "Chitra"),
    ]


def test_an_administrator_cannot_put_themselves_into_office(town: Town) -> None:
    board = Board(town, "onboarding")
    own = add_party(board.admin, board.society, "Asha", ASHA)
    give_login(board.admin, board.society, own, board.admin)
    bimal, treasurer = board.someone("Bimal", BIMAL)
    ok(board.propose(own, "chairman"))
    mine = board.holding("Asha", "chairman")
    assert mine["status"] == "proposed"
    refused(board.act(board.admin, mine, "approve"), 403, "access.denied")
    ok(board.propose(bimal, "treasurer"))
    ok(board.act(treasurer, mine, "approve"))
    assert "committee.holding.confirm" in board.admin.permissions(board.society)


def test_who_agrees_to_whom(town: Town) -> None:
    board = Board(town)
    chair = town.person(BIMAL, board.society, "chairman")
    secretary = town.person(CHITRA, board.society, "secretary")
    devan, person = board.someone("Devan", DEVAN)
    ok(board.propose(devan, "treasurer", secretary))
    waiting = board.holding("Devan", "treasurer")
    assert person.permissions(board.society) == MEMBER_PERMISSIONS
    refused(board.propose(devan, "treasurer"), 409, "committee.already_holds")
    refused(board.act(secretary, waiting, "approve"), 403, "access.denied")
    town.second_factor(chair.session_id, fresh=False)
    refused(board.act(chair, waiting, "approve"), 401, "auth.step_up_needed")
    town.second_factor(chair.session_id, fresh=True)
    ok(board.act(chair, waiting, "approve"))
    refused(board.act(chair, waiting, "reject"), 409, "committee.holding_not_open")
    assert "committee.holding.approve" in person.permissions(board.society)
    # The secretary proposes a new chairman, and so cannot be the one who agrees.
    ok(board.propose(devan, "chairman", secretary))
    waiting = board.holding("Devan", "chairman")
    refused(board.act(secretary, waiting, "approve"), 403, "committee.second_person_needed")
    refused(board.act(person, waiting, "approve"), 403, "committee.second_person_needed")
    ok(board.act(chair, waiting, "reject"))


def test_a_successor_ends_the_time_of_the_predecessor(town: Town) -> None:
    board = Board(town)
    chair = town.person(BIMAL, board.society, "chairman")
    secretary = town.person(CHITRA, board.society, "secretary")
    devan, successor = board.someone("Devan", DEVAN)
    ok(board.propose(devan, "chairman", since="2027-01-17"))
    ok(board.act(secretary, board.holding("Devan", "chairman"), "approve"))
    assert "committee.holding.confirm" in chair.permissions(board.society)
    assert "committee.holding.confirm" not in successor.permissions(board.society)
    town.clock.advance(timedelta(days=2))
    chair, successor = town.person(BIMAL), town.person(DEVAN)
    assert chair.permissions(board.society) == MEMBER_PERMISSIONS
    assert "committee.holding.confirm" in successor.permissions(board.society)


def test_somebody_acting_fills_an_empty_office_for_a_while(town: Town) -> None:
    board = Board(town)
    chair = town.person(BIMAL, board.society, "chairman")
    town.person(CHITRA, board.society, "secretary")
    devan, person = board.someone("Devan", DEVAN)
    acting: dict[str, Any] = {"kind": "acting", "until": "2027-01-17"}
    refused(board.propose(devan, "secretary", kind="acting"), 422, "request.invalid")
    ok(board.propose(devan, "secretary", **acting))
    refused(
        board.act(chair, board.holding("Devan", "secretary"), "approve"),
        409,
        "committee.seat_taken",
    )
    ok(board.act(board.admin, board.holding("Devan", "secretary"), "end"))
    ok(board.propose(devan, "treasurer", **acting))
    ok(board.act(chair, board.holding("Devan", "treasurer"), "approve"))
    assert "committee.holding.approve" in person.permissions(board.society)
    town.clock.advance(timedelta(days=2))
    assert town.person(DEVAN).permissions(board.society) == MEMBER_PERMISSIONS


def test_an_office_ends_at_once_but_never_the_last_one(town: Town) -> None:
    board = Board(town)
    chair = town.person(BIMAL, board.society, "chairman")
    refused(
        board.act(board.admin, board.holding("Somebody", "chairman"), "end"),
        409,
        "committee.last_office_holder",
    )
    devan, person = board.someone("Devan", DEVAN)
    ok(board.propose(devan, "treasurer"))
    ok(board.act(chair, board.holding("Devan", "treasurer"), "approve"))
    refused(board.act(chair, board.holding("Devan", "treasurer"), "end"), 403, "access.denied")
    ok(board.act(board.admin, board.holding("Somebody", "chairman"), "end"))
    assert chair.permissions(board.society) == MEMBER_PERMISSIONS
    assert board.in_office(chair) == [("treasurer", "Devan")]
    ok(person.inside(board.society, "GET", "/office-holdings"))
    refused(chair.inside(board.society, "GET", "/office-holdings"), 403, "access.denied")


def test_an_office_belongs_to_the_register_and_not_to_the_login(town: Town) -> None:
    """Without a login it gives no access. Whoever returns is still what the register says."""
    board = Board(town)
    chair = town.person(BIMAL, board.society, "chairman")
    end = f"/memberships/{chair.membership}/end"
    ok(board.admin.inside(board.society, "POST", end, WHY))
    refused(chair.inside(board.society, "GET", "/committee"), 404, "resource.not_found")
    ok(board.admin.invite(board.society, BIMAL))
    ok(chair.accept(chair.offers()[0]["id"]))
    assert "committee.holding.confirm" in chair.permissions(board.society)


def test_a_committee_is_corrected(town: Town) -> None:
    board = Board(town)
    again = {"starts_on": "2027-01-01", "basis": "election"}
    refused(
        board.admin.inside(board.society, "POST", "/committee-terms", again),
        409,
        "committee.term_known",
    )
    path = f"/committee-terms/{board.term['id']}"
    body = again | {"version": 1, "planned_end": "2026-01-01"}
    refused(board.admin.inside(board.society, "PUT", path, body), 422, "request.invalid")
    body["planned_end"] = "2031-12-31"
    assert ok(board.admin.inside(board.society, "PUT", path, body)).json()["version"] == 2
    seen = ok(board.admin.inside(board.society, "GET", "/committee")).json()
    assert (seen["in_office_since"], seen["planned_end"]) == ("2027-01-01", "2031-12-31")


def test_the_database_allows_one_chairman_at_a_time(town: Town) -> None:
    board = Board(town)
    party = add_party(board.admin, board.society, "Devan", DEVAN)
    town.person(BIMAL, board.society, "chairman")
    with (
        pytest.raises(IntegrityError),
        town.app_db.society_transaction(context_for(board.society), FakeAccess()) as uow,
    ):
        uow.session.add(
            OfficeHolding(
                id=uuid.uuid7(),
                society_id=board.society,
                term_id=uuid.UUID(board.term["id"]),
                party_id=uuid.UUID(party["id"]),
                office="chairman",
                kind="elected",
                status="approved",
                reason="r",
                period=Range(None, None),
                created_at=town.clock.now(),
            )
        )
