"""Whole societies with people who are really signed in. The tests act through the API."""

import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import select, update

from app.core.access import DenyAll
from app.core.database import Database
from app.core.events import EventProcessor
from app.core.http import ApiServices
from app.core.relay import OutboxRelay
from app.entrypoints.api import create_app
from app.entrypoints.composition import build_catalogue
from app.modules.access.api.dependencies import AccessHttp
from app.modules.audit.infrastructure.tables import AuditRecord
from app.modules.identity.api.dependencies import IdentityHttp
from app.modules.identity.infrastructure.tables import UserSession
from app.modules.identity.public import Contact, ContactKind, SessionAuthenticator
from app.modules.platform.application.societies import invite_administrator
from app.modules.platform.application.staff_access import StaffUnitOfWork
from app.modules.platform.infrastructure.tables import SocietyRegistration
from devtools.local_files import LocalFiles
from devtools.local_messages import LocalMailbox, LocalPhones
from tests.conftest import FakeClock, add_member, context_for
from tests.test_events import FakeQueue
from tests.test_identity import World

ASHA, BIMAL, CHITRA, DEVAN = (f"900000000{n}" for n in range(1, 5))
WHY = {"reason": "general meeting of 1 January"}


@dataclass
class Town:
    """Several societies and the people in them."""

    world: World
    app_db: Database
    platform_db: Database
    relay_db: Database
    retention_db: Database
    access: AccessHttp
    phones: LocalPhones

    @property
    def clock(self) -> FakeClock:
        return self.world.clock

    def society(self, name: str = "Green Park", status: str = "active") -> uuid.UUID:
        society_id, now = uuid.uuid7(), self.clock.now()
        with self.platform_db.transaction() as session:
            session.add(
                SocietyRegistration(
                    society_id=society_id,
                    name=name,
                    organisation_type="cooperative_housing_society",
                    state_code="MH",
                    status=status,
                    version=1,
                    creation_key=str(society_id),
                    created_at=now,
                    updated_at=now,
                )
            )
        return society_id

    def set_status(self, society: uuid.UUID, status: str) -> None:
        with self.platform_db.transaction() as session:
            session.execute(
                update(SocietyRegistration)
                .where(SocietyRegistration.society_id == society)
                .values(status=status)
            )

    def person(self, phone: str, society: uuid.UUID | None = None, *roles: str) -> Resident:
        """Signed in, with a second factor used just now."""
        tokens = self.world.sign_in(phone).tokens
        self.second_factor(tokens["session_id"], fresh=True)
        user_id = uuid.UUID(tokens["user_id"])
        membership = add_member(self.app_db, society, user_id, *roles) if society else None
        return Resident(
            self.world.client, tokens["access_token"], user_id, tokens["session_id"], membership
        )

    def second_factor(self, session_id: str, *, fresh: bool) -> None:
        used = self.clock.now() if fresh else self.clock.now() - timedelta(minutes=11)
        with self.world.identity.services.database.transaction() as session:
            session.execute(
                update(UserSession)
                .where(UserSession.id == uuid.UUID(session_id))
                .values(second_factor_at=used)
            )

    def invite_first_administrator(self, society: uuid.UUID, phone: str) -> None:
        """What the platform console does, followed by the society's worker."""
        contact = self.access.vault.protect(Contact.parse(ContactKind.PHONE, phone))
        with self.platform_db.transaction() as session:
            uow = StaffUnitOfWork(session, uuid.uuid7(), "super_admin", "test-request")
            invite_administrator(uow, self.clock, society, "Asha", contact)
        assert self.run_workers()

    def run_workers(self) -> int:
        """Everything that is due now, and what follows from it. Returns the number of events."""
        catalogue = build_catalogue(self.clock, [self.phones], self.retention_db)
        processor = EventProcessor(self.app_db, catalogue, self.access.control, self.clock)
        done = 0
        while True:
            queue = FakeQueue()
            if not OutboxRelay(self.relay_db, queue, self.clock).run_once():
                return done
            for message in queue.messages:
                processor.process(message.event_id, message.event_type, message.society_id)
            done += len(queue.messages)

    def audited(self, society: uuid.UUID) -> list[str]:
        with self.app_db.society_transaction(context_for(society), DenyAll()) as uow:
            return list(uow.session.scalars(select(AuditRecord.action).order_by(AuditRecord.id)))


@dataclass
class Resident:
    client: TestClient
    token: str
    user_id: uuid.UUID
    session_id: str
    membership: uuid.UUID | None

    def send(self, method: str, path: str, body: Any = None) -> Response:
        response: Response = self.client.request(
            method, f"/api/v1{path}", json=body, headers={"Authorization": f"Bearer {self.token}"}
        )
        return response

    def inside(self, society: uuid.UUID, method: str, path: str, body: Any = None) -> Response:
        return self.send(method, f"/societies/{society}{path}", body)

    def permissions(self, society: uuid.UUID) -> set[str]:
        response = self.inside(society, "GET", "/capabilities")
        assert response.status_code == 200, response.text
        return set(response.json()["permissions"])

    def propose(self, society: uuid.UUID, member: Resident, role: str, **extra: Any) -> Response:
        body = {"membership_id": str(member.membership), "role": role, **WHY, **extra}
        return self.inside(society, "POST", "/role-assignments", body)

    def decide(self, society: uuid.UUID, proposal: Response, what: str) -> Response:
        path = f"/role-assignments/{proposal.json()['id']}/{what}"
        return self.inside(society, "POST", path, WHY)

    def invite(self, society: uuid.UUID, phone: str) -> Response:
        body = {"display_name": "Somebody", "contact_kind": "phone", "contact": phone}
        return self.inside(society, "POST", "/invitations", body)

    def offers(self) -> list[dict[str, Any]]:
        return list(self.send("GET", "/me/invitations").json()["items"])

    def accept(self, invitation_id: str) -> Response:
        return self.send("POST", f"/me/invitations/{invitation_id}/accept")


def build_town(
    app_db: Database,
    platform_db: Database,
    relay_db: Database,
    retention_db: Database,
    clock: FakeClock,
    mailbox: LocalMailbox,
    identity: IdentityHttp,
    access_http: AccessHttp,
    files: LocalFiles,
) -> Town:
    services = ApiServices(
        app_db, SessionAuthenticator(identity.services.tokens, clock), access_http.control, clock
    )
    app = create_app(services, identity, access_http, files=files.storage())
    files.serve(app)
    client = TestClient(app, base_url="https://testserver")
    world = World(client, clock, mailbox, identity)
    return Town(world, app_db, platform_db, relay_db, retention_db, access_http, LocalPhones())


def refused(response: Response, status: int, code: str) -> Any:
    assert (response.status_code, response.json().get("code")) == (status, code), response.text
    return response.json()


def ok(response: Response) -> Response:
    assert response.is_success, response.text
    return response
