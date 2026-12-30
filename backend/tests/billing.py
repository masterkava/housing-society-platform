"""A society that bills its members, through the API. It has the flats of the example year."""

import uuid
from dataclasses import dataclass, field
from typing import Any

from httpx2 import Response
from sqlalchemy import select

from app.core.events import EventProcessor
from app.core.relay import OutboxRelay
from app.entrypoints.composition import build_catalogue
from app.modules.people.infrastructure.tables import Party
from app.modules.society.infrastructure.tables import Unit
from devtools.example_year import add_register
from tests.books import Bookkeeping, keep_books
from tests.conftest import FakeAccess, context_for
from tests.test_events import FakeQueue
from tests.test_people import add_party, give_login
from tests.town import ASHA, Resident, Town, ok

DECIDED = {"decision": "general meeting of 1 April"}
POLICY = {
    "starts_on": "2026-04-01",
    "months": 1,
    "due_days": 9,
    "grace_days": 0,
    "interest_percent": "12",
    **DECIDED,
}
SERVICE = {"method": "fixed", "amount": "3000.00"}
ONCE = "Idempotency-Key"


@dataclass
class Billing:
    town: Town
    books: Bookkeeping
    admin: Resident
    units: dict[str, str]
    people: dict[str, str]
    heads: dict[str, str] = field(default_factory=dict)

    @property
    def society(self) -> uuid.UUID:
        return self.books.society

    def read(self, path: str, who: Resident | None = None) -> Any:
        return self.books.read(path, who)

    def send(
        self, who: str, path: str, body: Any = None, method: str = "POST", key: str | None = None
    ) -> Response:
        resident: Resident = getattr(self.books, who)
        response: Response = resident.client.request(
            method,
            f"/api/v1/societies/{self.society}{path}",
            json=body,
            headers={
                "Authorization": f"Bearer {resident.token}",
                ONCE: key or str(uuid.uuid4()),
            },
        )
        return response

    def do(self, who: str, path: str, body: Any = None, method: str = "POST") -> Any:
        return ok(self.send(who, path, body, method)).json()

    # Settings

    def policy(self, **changes: Any) -> Any:
        return self.do("accountant", "/billing-policies", {**POLICY, **changes})

    def head(
        self,
        name: str,
        rule: dict[str, Any],
        *,
        fund: str = "General",
        income: str | None = "4010",
        purpose: str = "other",
        starts_on: str = "2026-04-01",
        per: str = "month",
        **more: Any,
    ) -> str:
        body = {
            "name": name,
            "purpose": purpose,
            "fund_id": self.books.fund(fund),
            "income_account_id": self.books.account(income) if income else None,
            "position": len(self.heads),
            **more,
        }
        head = self.do("accountant", "/charge-heads", body)
        self.heads[name] = str(head["id"])
        self.price(name, rule, starts_on=starts_on, per=per)
        return self.heads[name]

    def price(self, name: str, rule: dict[str, Any], **more: Any) -> Any:
        body = {"starts_on": "2026-04-01", "per": "month", "rule": rule, **DECIDED, **more}
        return self.do("accountant", f"/charge-heads/{self.heads[name]}/prices", body)

    # Runs

    def draft(self, starts_on: str, **more: Any) -> Any:
        body = {"starts_on": starts_on, "bill_date": starts_on, **more}
        return self.do("accountant", "/bill-runs", body)

    def issue(self, starts_on: str, **more: Any) -> Any:
        """Prepared, approved and issued."""
        run = self.draft(starts_on, **more)
        self.do("accountant", f"/bill-runs/{run['id']}/submit")
        self.do("treasurer", f"/bill-runs/{run['id']}/approve")
        self.work()
        found = self.read(f"/bill-runs/{run['id']}")
        assert (found["status"], found["problem"]) == ("issued", None), found
        return found

    def work(self) -> None:
        """What the worker does, until nothing is waiting."""
        town = self.town
        processor = EventProcessor(
            town.app_db, build_catalogue(town.clock), town.access.control, town.clock
        )
        while True:
            queue = FakeQueue()
            OutboxRelay(town.relay_db, queue, town.clock).run_once()
            if not queue.messages:
                return
            for message in queue.messages:
                processor.process(message.event_id, message.event_type, message.society_id)

    # The register

    def office(self, method: str, path: str, body: Any = None) -> Any:
        return ok(self.admin.inside(self.society, method, path, body)).json()

    def own(self, flat: str, since: str, *owners: str) -> None:
        """A sale, or a co-owner who joins or leaves. The first owner is whom the society writes
        to. Names that are not known yet are added."""
        for name in owners:
            if name not in self.people:
                self.people[name] = add_party(self.admin, self.society, name)["id"]
        body = {
            "owners": [{"party_id": self.people[name]} for name in owners],
            "primary_party_id": self.people[owners[0]],
            "since": since,
            "basis": "resale",
        }
        self.office("POST", f"/units/{self.units[flat]}/ownership", body)

    def with_login(self, name: str, phone: str) -> Resident:
        """Somebody of the register who has joined."""
        party = self.people[name]
        body = {"kind": "phone", "value": phone}
        found = self.office("POST", f"/parties/{party}/contact-points", body)
        person = self.town.person(phone)
        give_login(self.admin, self.society, found, person)
        return person

    # What came of it

    def account(self, flat: str) -> Any:
        found = [
            one
            for one in self.read("/receivable-accounts")["items"]
            if one["flat"] == flat and one["closed_to_bills_on"] is None
        ]
        return self.read(f"/receivable-accounts/{found[0]['id']}")

    def invoice(self, flat: str, starts_on: str) -> Any:
        account = self.account(flat)
        rows = self.read(f"/invoices?account_id={account['id']}")["items"]
        found = next(row for row in rows if row["starts_on"] == starts_on)
        return self.read(f"/invoices/{found['id']}")

    def adjust(self, kind: str, flat: str, on: str, **more: Any) -> Any:
        """Prepared by the accountant and approved by whoever has to."""
        body = {
            "kind": kind,
            "account_id": self.account(flat)["id"],
            "on": on,
            "reason": "committee decision",
            **more,
        }
        row = self.do("accountant", "/adjustments", body)
        row = self.do("treasurer", f"/adjustments/{row['id']}/approve")
        if row["status"] == "approved":
            row = self.do("chairman", f"/adjustments/{row['id']}/second")
        return row

    def sound(self) -> None:
        assert self.books.failing_checks() == []


def set_up(town: Town, months: int = 12, **policy: Any) -> Billing:
    """Every flat pays 3,000 for services, 300 for water and 200 to the sinking fund a month."""
    books = keep_books(town, months=months)
    with town.app_db.society_transaction(context_for(books.society), FakeAccess()) as uow:
        add_register(uow, town.clock)
        units = {row.label: str(row.id) for row in uow.session.scalars(select(Unit))}
        people = {row.display_name: str(row.id) for row in uow.session.scalars(select(Party))}
    admin = town.person(ASHA, books.society, "society_admin")
    billing = Billing(town, books, admin, units, people)
    billing.policy(**policy)
    billing.head("Service charges", SERVICE)
    billing.head("Water", {"method": "shared", "total": "2400.00"}, income="4020")
    billing.head(
        "Sinking fund", {"method": "fixed", "amount": "200.00"}, fund="Sinking fund", income=None
    )
    return billing
