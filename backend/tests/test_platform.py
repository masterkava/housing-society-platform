"""The platform API: who may use it, and the life of a society."""

import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import select, update

from app.core.database import Database
from app.core.http import StrictRoute
from app.core.tables import OutboxDispatch
from app.entrypoints.composition import build_vault
from app.entrypoints.platform_api import create_app
from app.modules.audit.infrastructure.tables import PlatformAuditRecord
from app.modules.platform.api.dependencies import PlatformServices, staff_permission
from app.modules.platform.application.staff import add_staff
from app.modules.platform.application.staff_tokens import StaffTokens
from app.modules.platform.infrastructure.tables import SocietyRegistration, StaffMember
from app.modules.platform.public import SocietyStatus, read_status
from devtools.local_settings import local_settings
from tests.conftest import FakeAccess, FakeClock, context_for

KEY, OTHER_KEY = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
VAULT = build_vault(local_settings("ci", "", ""))
NEW = {
    "name": "Green Park",
    "organisation_type": "cooperative_housing_society",
    "state_code": "MH",
}


def token(subject: str, key: Any = KEY, algorithm: str = "ES256", **changes: Any) -> str:
    now = datetime.now(UTC)
    claims = {
        "iss": "https://staff.example",
        "aud": "console",
        "sub": subject,
        "iat": now,
        "exp": now + timedelta(minutes=5),
    }
    return jwt.encode(claims | changes, key, algorithm=algorithm, headers={"kid": "k1"})


@pytest.fixture
def api(platform_db: Database, clock: FakeClock) -> FastAPI:
    tokens = StaffTokens(
        issuer="https://staff.example", audience="console", find_key=lambda _: KEY.public_key()
    )
    with platform_db.transaction() as session:
        add_staff(session, clock, subject="admin", display_name="Admin", role="super_admin")
        add_staff(session, clock, subject="ops", display_name="Ops", role="operations")
    return create_app(PlatformServices(platform_db, tokens, VAULT, clock))


def client_for(api: FastAPI, subject: str) -> TestClient:
    return TestClient(api, headers={"Authorization": f"Bearer {token(subject)}"})


@pytest.fixture
def admin(api: FastAPI) -> TestClient:
    return client_for(api, "admin")


def refused(response: Response, status: int, code: str) -> None:
    assert (response.status_code, response.json()["code"]) == (status, code), response.text


def register(client: TestClient, key: str = "key-00000001", **changes: str) -> Response:
    response: Response = client.post(
        "/platform/v1/societies", json=NEW | changes, headers={"Idempotency-Key": key}
    )
    return response


def operations(api: FastAPI) -> Iterator[tuple[str, str]]:
    for path, methods in api.openapi()["paths"].items():
        for method in methods:
            yield method.upper(), path.format(society_id=uuid.uuid7())


def test_every_operation_needs_a_valid_staff_token(api: FastAPI) -> None:
    client = TestClient(api)
    bad = [
        "x",
        token("admin", OTHER_KEY),
        token("admin", aud="hsp-society-api"),
        token("admin", iss="https://evil.example"),
        token("admin", exp=datetime.now(UTC) - timedelta(minutes=5)),
        token("admin", "secret" * 8, "HS256"),
    ]
    for method, path in operations(api):
        refused(client.request(method, path), 401, "auth.not_signed_in")
        for value in bad:
            headers = {"Authorization": f"Bearer {value}"}
            refused(client.request(method, path, headers=headers), 401, "auth.not_signed_in")
        stranger = client_for(api, "somebody-else").request(method, path)
        refused(stranger, 403, "platform.not_staff")


def test_an_unreachable_identity_provider_is_not_a_refusal(
    platform_db: Database, clock: FakeClock
) -> None:
    keys = jwt.PyJWKClient("http://127.0.0.1:1/keys", timeout=1)
    tokens = StaffTokens(issuer="i", audience="a", find_key=keys.get_signing_key_from_jwt)
    api = create_app(PlatformServices(platform_db, tokens, VAULT, clock))
    refused(client_for(api, "admin").get("/platform/v1/me"), 503, "service.unavailable")


def test_every_operation_but_one_declares_a_permission(api: FastAPI) -> None:
    undeclared = []
    for route in iter_route_contexts(api.routes):
        if (route.path or "").startswith("/platform/"):
            assert isinstance(route.original_route, StrictRoute)
            if staff_permission(route.dependant) is None:
                undeclared.append(route.path)
    assert undeclared == ["/platform/v1/me"]


def test_a_former_staff_member_is_refused_at_once(
    api: FastAPI, admin: TestClient, migrator: Any
) -> None:
    assert admin.get("/platform/v1/me").json()["display_name"] == "Admin"
    with migrator.begin() as connection:
        connection.exec_driver_sql("SET LOCAL row_security = on")
        connection.exec_driver_sql(
            "CREATE POLICY test_only ON platform.staff_member TO migrator USING (true)"
        )
        connection.execute(update(StaffMember).values(ended_at=datetime.now(UTC)))
        connection.exec_driver_sql("DROP POLICY test_only ON platform.staff_member")
    refused(admin.get("/platform/v1/me"), 403, "platform.not_staff")


def test_operations_staff_register_but_do_not_activate(api: FastAPI) -> None:
    ops = client_for(api, "ops")
    assert ops.get("/platform/v1/me").json()["permissions"] == [
        "platform.society.create",
        "platform.society.read",
    ]
    society = register(ops).json()["society_id"]
    path = f"/platform/v1/societies/{society}/activate"
    refused(ops.post(path, json={"reason": "ready"}), 403, "access.denied")


def test_the_life_of_a_society(
    admin: TestClient, platform_db: Database, app_db: Database, society_b: uuid.UUID
) -> None:
    created = register(admin)
    assert created.status_code == 201
    society = created.json()
    assert (society["status"], society["activated_at"]) == ("onboarding", None)
    url = f"/platform/v1/societies/{society['society_id']}"

    def change(action: str) -> Response:
        response: Response = admin.post(f"{url}/{action}", json={"reason": f"please {action}"})
        return response

    refused(change("suspend"), 409, "society.status_change_refused")
    active = change("activate").json()
    assert active["status"] == "active"
    assert active["activated_at"] is not None
    refused(change("activate"), 409, "society.status_change_refused")
    assert change("suspend").json()["status"] == "suspended"
    assert change("activate").json()["activated_at"] == active["activated_at"]
    assert admin.get(url).json()["status"] == "active"
    unknown = f"/platform/v1/societies/{uuid.uuid7()}"
    refused(admin.get(unknown), 404, "resource.not_found")
    refused(admin.post(f"{unknown}/activate", json={"reason": "why"}), 404, "resource.not_found")

    with platform_db.transaction() as session:
        records = session.execute(
            select(PlatformAuditRecord.action, PlatformAuditRecord.reason).order_by(
                PlatformAuditRecord.id
            )
        ).all()
    assert [r.reason for r in records] == [
        None,
        "please activate",
        "please suspend",
        "please activate",
    ]

    # The application sees the registry entry of its current society, and no other.
    society_id = uuid.UUID(society["society_id"])
    with app_db.society_transaction(context_for(society_id), FakeAccess()) as uow:
        assert read_status(uow.session, society_id) is SocietyStatus.ACTIVE
    with app_db.society_transaction(context_for(society_b), FakeAccess()) as uow:
        assert read_status(uow.session, society_id) is None


def test_an_administrator_is_invited_without_showing_the_contact(
    api: FastAPI, admin: TestClient, platform_db: Database
) -> None:
    url = f"/platform/v1/societies/{register(admin).json()['society_id']}"
    person = {"display_name": "Asha", "contact_kind": "phone", "contact": "9000000001"}
    invited = client_for(api, "ops").post(f"{url}/invite-administrator", json=person)
    assert (invited.status_code, invited.json()["administrator_name"]) == (200, "Asha")
    assert "9000000001" not in invited.text
    bad = admin.post(f"{url}/invite-administrator", json=person | {"contact": "12"})
    refused(bad, 422, "request.invalid")
    assert bad.json()["errors"][0]["field"] == "body.contact"

    with platform_db.transaction() as session:
        # The platform leaves an event for the society, which it cannot see afterwards.
        assert session.scalars(select(OutboxDispatch)).all() == []
        session.execute(update(SocietyRegistration).values(status="closed"))
    closed = admin.post(f"{url}/invite-administrator", json=person)
    refused(closed, 409, "society.status_change_refused")


def test_activity_names_the_person_and_the_society(api: FastAPI, admin: TestClient) -> None:
    ops = client_for(api, "ops")
    first = register(ops).json()["society_id"]
    register(admin, key="key-00000002", name="Lake View")
    admin.post(f"/platform/v1/societies/{first}/activate", json={"reason": "offices filled"})
    everything = admin.get("/platform/v1/activity").json()["items"]
    assert [(a["staff_name"], a["action"], a["society_name"], a["reason"]) for a in everything] == [
        ("Admin", "platform.society.status_changed", "Green Park", "offices filled"),
        ("Admin", "platform.society.registered", "Lake View", None),
        ("Ops", "platform.society.registered", "Green Park", None),
    ]
    assert everything[0]["changes"] == {"status": {"old": "onboarding", "new": "active"}}
    page = admin.get("/platform/v1/activity", params={"society_id": first, "limit": 1}).json()
    assert (len(page["items"]), page["next_cursor"] is None) == (1, False)
    refused(ops.get("/platform/v1/activity"), 403, "access.denied")


def test_registering_twice_with_one_key_creates_one_society(
    admin: TestClient, platform_db: Database
) -> None:
    with ThreadPoolExecutor(6) as threads:
        answers = list(threads.map(lambda _: register(admin).json()["society_id"], range(6)))
    assert len(set(answers)) == 1
    refused(register(admin, name="Lake View"), 422, "idempotency.key_reused")
    with platform_db.transaction() as session:
        assert len(session.scalars(select(SocietyRegistration.society_id)).all()) == 1


def test_societies_are_listed_in_pages(admin: TestClient) -> None:
    for number in range(5):
        register(admin, key=f"key-0000000{number}", name=f"Society {number}")
    seen: list[str] = []
    cursor: dict[str, str] = {}
    while True:
        page = admin.get("/platform/v1/societies", params={"limit": "2"} | cursor).json()
        seen += [item["name"] for item in page["items"]]
        if page["next_cursor"] is None:
            break
        cursor = {"cursor": page["next_cursor"]}
    assert seen == [f"Society {n}" for n in (4, 3, 2, 1, 0)]


@pytest.mark.parametrize(
    "change", [{"state_code": "XX"}, {"name": "  "}, {"organisation_type": "club"}, {"extra": "x"}]
)
def test_bad_input_is_refused(admin: TestClient, change: dict[str, str]) -> None:
    refused(register(admin, **change), 422, "request.invalid")
