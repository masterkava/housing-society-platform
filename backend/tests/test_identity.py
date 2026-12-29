"""Signing in, sessions and account security, through the API with the real identity module."""

import http.server
import threading
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import jwt
import pyotp
import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import func, select, text, update

from app.core.access import Principal
from app.core.crypto import FieldCipher, KeyedHash
from app.core.database import Base, Database, enter_user
from app.core.http import ApiServices
from app.entrypoints.api import create_app
from app.modules.access.api.society_routes import AccessHttp
from app.modules.audit.infrastructure.tables import AccountAuditRecord
from app.modules.identity.api.auth_routes import COOKIE
from app.modules.identity.api.dependencies import IdentityHttp
from app.modules.identity.application.access_tokens import AccessTokens
from app.modules.identity.application.services import address_group
from app.modules.identity.domain.contact import Contact, ContactKind, NotAContact
from app.modules.identity.infrastructure.breached_passwords import PwnedPasswords
from app.modules.identity.infrastructure.tables import UserAccount, UserSession
from app.modules.identity.public import SessionAuthenticator
from app.modules.notifications.infrastructure.tables import AccountDelivery
from app.modules.notifications.public import SendFailed
from devtools.local_messages import LocalMailbox
from tests.conftest import FakeAccess, FakeClock, KnownBreaches

PHONE, EMAIL = "9000000001", "asha@example.com"
ORIGIN = {"Origin": "http://localhost:5173"}
PASSWORD = "seven green parrots"


@dataclass
class Person:
    """One device of one person."""

    client: TestClient
    tokens: dict[str, Any]

    def request(self, method: str, path: str, body: Any = None) -> Response:
        response: Response = self.client.request(
            method,
            f"/api/v1/me{path}",
            json=body,
            headers={"Authorization": f"Bearer {self.tokens['access_token']}"},
        )
        return response

    def refresh(self, token: str | None = None) -> Response:
        response: Response = self.client.post(
            "/api/v1/auth/token-refreshes",
            json={"refresh_token": token or self.tokens["refresh_token"]},
        )
        return response


@dataclass
class World:
    client: TestClient
    clock: FakeClock
    mailbox: LocalMailbox
    identity: IdentityHttp

    def ask(self, value: str = PHONE, kind: str = "phone") -> Response:
        response: Response = self.client.post(
            "/api/v1/auth/codes", json={"kind": kind, "value": value}
        )
        return response

    def last_code(self) -> str:
        return self.mailbox.messages[-1].values["code"]

    def enter(self, challenge_id: str, code: str, **extra: Any) -> Response:
        response: Response = self.client.post(
            "/api/v1/auth/code-sign-ins",
            json={"challenge_id": challenge_id, "code": code, "client": "mobile"} | extra,
            headers=ORIGIN,
        )
        return response

    def sign_in(self, value: str = PHONE, kind: str = "phone", **extra: Any) -> Person:
        self.clock.advance(timedelta(seconds=31))
        sent = self.ask(value, kind)
        assert sent.status_code == 202, sent.text
        response = self.enter(sent.json()["challenge_id"], self.last_code(), **extra)
        assert response.status_code == 200, response.text
        return Person(self.client, response.json())

    def actions(self) -> list[tuple[str, str | None]]:
        with self.identity.services.database.transaction() as session:
            rows = session.execute(
                select(AccountAuditRecord.action, AccountAuditRecord.reason).order_by(
                    AccountAuditRecord.id
                )
            )
            return [(row.action, row.reason) for row in rows]


@pytest.fixture
def world(
    app_db: Database,
    clock: FakeClock,
    mailbox: LocalMailbox,
    identity: IdentityHttp,
    access_http: AccessHttp,
) -> World:
    services = ApiServices(
        app_db, SessionAuthenticator(identity.services.tokens, clock), FakeAccess(), clock
    )
    client = TestClient(create_app(services, identity, access_http), base_url="https://testserver")
    return World(client, clock, mailbox, identity)


def refused(response: Response, status: int, code: str) -> None:
    assert (response.status_code, response.json().get("code")) == (status, code), response.text


# Codes


@pytest.mark.parametrize(
    "raw", ["9000000001", "+91 90000 00001", "919000000001", "09000000001", "90000-00001"]
)
def test_one_phone_number_has_one_form(raw: str) -> None:
    assert Contact.parse(ContactKind.PHONE, raw).value == "+919000000001"


def test_a_number_that_begins_like_the_country_code_is_kept_whole() -> None:
    assert Contact.parse(ContactKind.PHONE, "9198765432").value == "+919198765432"


@pytest.mark.parametrize(
    ("kind", "raw"),
    [
        (ContactKind.PHONE, "12345"),
        (ContactKind.PHONE, "5000000001"),
        (ContactKind.PHONE, "+14155550100"),
        (ContactKind.PHONE, "९000000001"),
        (ContactKind.EMAIL, "asha"),
        (ContactKind.EMAIL, "asha@example"),
        (ContactKind.EMAIL, "a@b@example.com"),
        (ContactKind.EMAIL, "asha@example.com\nbcc: x@example.com"),
    ],
)
def test_other_values_are_not_contacts(kind: ContactKind, raw: str) -> None:
    with pytest.raises(NotAContact):
        Contact.parse(kind, raw)


def test_a_code_signs_in_and_finds_the_same_account_again(world: World) -> None:
    first = world.sign_in("+91 90000 00001")
    profile = first.request("GET", "").json()
    assert profile == {
        "id": first.tokens["user_id"],
        "phone": "+919000000001",
        "email": None,
        "has_password": False,
        "has_authenticator": False,
    }
    second = world.sign_in(PHONE)
    assert second.tokens["user_id"] == first.tokens["user_id"]
    assert second.tokens["session_id"] != first.tokens["session_id"]
    assert world.sign_in("9000000002").tokens["user_id"] != first.tokens["user_id"]
    assert [action for action, _ in world.actions()][:2] == [
        "identity.user_account.created",
        "identity.session.started",
    ]


def test_a_long_unused_number_opens_a_new_empty_account(world: World) -> None:
    person = world.sign_in()
    world.clock.advance(timedelta(days=89))
    assert world.sign_in().tokens["user_id"] == person.tokens["user_id"]
    world.clock.advance(timedelta(days=91))
    new_holder = world.sign_in()
    assert new_holder.tokens["user_id"] != person.tokens["user_id"]
    assert world.sign_in().tokens["user_id"] == new_holder.tokens["user_id"]


def test_the_old_owner_keeps_the_account_through_email(world: World) -> None:
    person = with_password(world)
    world.clock.advance(timedelta(days=91))
    new_holder = world.sign_in()
    assert new_holder.request("GET", "").json()["email"] is None
    assert new_holder.request("GET", "").json()["has_password"] is False
    old = Person(world.client, password_sign_in(world).json())
    assert old.tokens["user_id"] == person.tokens["user_id"]
    assert old.request("GET", "").json()["phone"] is None


def test_asking_for_a_code_does_not_reveal_an_account(world: World) -> None:
    world.sign_in(PHONE)
    world.clock.advance(timedelta(minutes=2))
    known, unknown = world.ask(PHONE), world.ask("9000000009")
    assert known.status_code == unknown.status_code == 202
    assert known.json().keys() == unknown.json().keys()
    known_text, unknown_text = (m.text[6:] for m in world.mailbox.messages[-2:])
    assert known_text == unknown_text


def test_a_code_works_once(world: World) -> None:
    challenge = world.ask().json()["challenge_id"]
    code = world.last_code()
    assert world.enter(challenge, code).status_code == 200
    refused(world.enter(challenge, code), 422, "auth.code_refused")


def test_a_code_is_used_once_by_simultaneous_requests(world: World) -> None:
    challenge, code = world.ask().json()["challenge_id"], world.last_code()
    with ThreadPoolExecutor(8) as threads:
        results = list(threads.map(lambda _: world.enter(challenge, code).status_code, range(8)))
    assert sorted(results) == [200] + [422] * 7


def test_a_code_expires(world: World) -> None:
    challenge, code = world.ask().json()["challenge_id"], world.last_code()
    world.clock.advance(timedelta(minutes=5))
    refused(world.enter(challenge, code), 422, "auth.code_refused")


def test_five_wrong_tries_end_a_code(world: World) -> None:
    challenge, code = world.ask().json()["challenge_id"], world.last_code()
    wrong = f"{(int(code) + 1) % 1_000_000:06d}"
    for _ in range(5):
        refused(world.enter(challenge, wrong), 422, "auth.code_refused")
    refused(world.enter(challenge, code), 422, "auth.code_refused")


def test_a_code_belongs_to_its_own_request(world: World) -> None:
    world.ask()
    code = world.last_code()
    other = world.ask("9000000002").json()["challenge_id"]
    if world.last_code() != code:
        refused(world.enter(other, code), 422, "auth.code_refused")
    refused(world.enter(str(uuid.uuid7()), code), 422, "auth.code_refused")


def test_codes_for_one_number_are_limited(world: World) -> None:
    assert world.ask().status_code == 202
    too_soon = world.ask()
    refused(too_soon, 429, "request.too_many")
    assert 0 < int(too_soon.headers["retry-after"]) <= 31
    for _ in range(4):
        world.clock.advance(timedelta(seconds=31))
        assert world.ask().status_code == 202
    world.clock.advance(timedelta(seconds=31))
    refused(world.ask(), 429, "request.too_many")
    assert world.ask("9000000002").status_code == 202
    world.clock.advance(timedelta(hours=1))
    assert world.ask().status_code == 202


def test_simultaneous_requests_cannot_pass_the_limit(world: World) -> None:
    with ThreadPoolExecutor(8) as threads:
        results = list(threads.map(lambda _: world.ask().status_code, range(8)))
    assert sorted(results) == [202] + [429] * 7


def test_codes_from_one_address_are_limited(world: World) -> None:
    for number in range(60):
        assert world.ask(f"90000001{number:02d}").status_code == 202
    refused(world.ask("9000000999"), 429, "request.too_many")


def test_an_ipv6_customer_counts_as_one_address() -> None:
    assert address_group("2001:db8:1:2::1") == address_group("2001:db8:1:2:ffff::9")
    assert address_group("2001:db8:1:2::1") != address_group("2001:db8:1:3::1")
    assert address_group("::ffff:192.0.2.1") == address_group("192.0.2.1") == "192.0.2.1"


def test_a_flood_of_codes_raises_an_alarm_and_then_stops(
    world: World, identity: IdentityHttp, capsys: pytest.CaptureFixture[str]
) -> None:
    from dataclasses import replace

    from app.core.errors import TooManyRequests
    from app.core.logging import configure_logging
    from app.modules.identity.application.codes import send_code
    from app.modules.identity.application.services import Caller, CodeBudget

    configure_logging("INFO")
    services = replace(identity.services, code_budget=CodeBudget(alarm=2, stop=3))

    def ask(number: int) -> None:
        contact = Contact.parse(ContactKind.PHONE, f"900000000{number}")
        send_code(services, Caller(f"192.0.2.{number}", "r"), contact)

    ask(1)
    ask(2)
    assert "code_volume_high" not in capsys.readouterr().out
    ask(3)
    assert "code_volume_high" in capsys.readouterr().out
    with pytest.raises(TooManyRequests):
        ask(4)


def test_a_provider_failure_is_retried_and_then_reported(world: World) -> None:
    world.mailbox.failures = [SendFailed("busy", temporary=True)]
    assert world.ask().status_code == 202
    world.mailbox.failures = [SendFailed("busy", temporary=True)] * 2
    refused(world.ask("9000000002"), 503, "auth.code_not_sent")
    world.mailbox.failures = [SendFailed("blocked", temporary=False)]
    refused(world.ask("9000000003"), 503, "auth.code_not_sent")
    with world.identity.services.database.transaction() as session:
        statuses = session.scalars(select(AccountDelivery.status).order_by(AccountDelivery.id))
        assert list(statuses) == ["sent", "failed", "failed"]


def test_nothing_readable_is_stored(world: World) -> None:
    person = world.sign_in(PHONE)
    code = world.last_code()
    person.request("POST", "/contact-changes", {"kind": "email", "value": EMAIL})
    dump = ""
    with world.identity.services.database.transaction() as session:
        for table in Base.metadata.sorted_tables:
            if table.schema in ("identity", "notifications") or "account_audit" in table.name:
                rows = session.scalars(text(f"SELECT t::text FROM {table.fullname} t"))
                dump += "\n".join(rows)
    assert person.tokens["session_id"] in dump
    for secret in ("9000000001", EMAIL, f",{code},", person.tokens["refresh_token"]):
        assert secret not in dump


# Sessions


def test_a_refresh_token_is_exchanged_for_a_new_one(world: World) -> None:
    person = world.sign_in()
    world.clock.advance(timedelta(minutes=10))
    assert person.request("GET", "").status_code == 401
    renewed = person.refresh()
    assert renewed.status_code == 200
    assert renewed.json()["session_id"] == person.tokens["session_id"]
    assert renewed.json()["refresh_token"] != person.tokens["refresh_token"]
    person.tokens = renewed.json()
    assert person.request("GET", "").status_code == 200


def test_reuse_of_an_old_refresh_token_ends_the_session(world: World) -> None:
    person = world.sign_in()
    stolen = person.tokens["refresh_token"]
    person.tokens = person.refresh().json()
    world.clock.advance(timedelta(seconds=31))
    refused(person.refresh(stolen), 401, "auth.session_ended")
    refused(person.refresh(), 401, "auth.session_ended")
    assert person.request("GET", "").status_code == 401
    assert world.actions()[-1] == ("identity.session.ended", "refresh_token_reused")
    assert world.mailbox.messages[-1].template == "session_reused"


def test_a_much_older_token_also_ends_the_session(world: World) -> None:
    person = world.sign_in()
    oldest = person.tokens["refresh_token"]
    for _ in range(3):
        person.tokens = person.refresh().json()
    # Still inside the grace time, but its successor was used, so no answer was lost.
    refused(person.refresh(oldest), 401, "auth.session_ended")
    refused(person.refresh(), 401, "auth.session_ended")


def test_a_lost_answer_does_not_sign_the_person_out(world: World) -> None:
    person = world.sign_in()
    lost = person.refresh().json()["refresh_token"]
    world.clock.advance(timedelta(seconds=20))
    person.tokens = person.refresh().json()
    assert person.refresh().status_code == 200
    # The answer that was believed lost turns up in other hands.
    world.clock.advance(timedelta(seconds=31))
    refused(person.refresh(lost), 401, "auth.session_ended")


def test_simultaneous_refreshes_leave_one_current_token(world: World) -> None:
    person = world.sign_in()
    with ThreadPoolExecutor(6) as threads:
        results = list(threads.map(lambda _: person.refresh(), range(6)))
    assert {r.status_code for r in results} == {200}
    with world.identity.services.database.transaction() as session:
        current = session.scalar(
            text("SELECT count(*) FROM identity.refresh_token WHERE used_at IS NULL")
        )
    assert current == 1


@pytest.mark.parametrize(
    ("client", "idle"), [("mobile", timedelta(days=30)), ("web", timedelta(hours=12))]
)
def test_an_unused_session_expires(world: World, client: str, idle: timedelta) -> None:
    person = world.sign_in(client=client)
    body = {"refresh_token": person.tokens["refresh_token"]} if client == "mobile" else {}

    def refresh() -> Response:
        response: Response = world.client.post(
            "/api/v1/auth/token-refreshes", json=body, headers=ORIGIN
        )
        return response

    world.clock.advance(idle)
    refused(refresh(), 401, "auth.session_ended")


def test_a_browser_gets_its_refresh_token_only_as_a_cookie(world: World) -> None:
    sent = world.ask().json()["challenge_id"]
    response = world.enter(sent, world.last_code(), client="web")
    assert response.json()["refresh_token"] is None
    cookie = response.headers["set-cookie"]
    for attribute in ("HttpOnly", "Secure", "SameSite=strict", "Path=/api/v1/auth"):
        assert attribute in cookie
    url = "/api/v1/auth/token-refreshes"
    refused(world.client.post(url, json={}), 403, "auth.origin_refused")
    foreign = {"Origin": "https://evil.example"}
    refused(world.client.post(url, json={}, headers=foreign), 403, "auth.origin_refused")
    renewed = world.client.post(url, json={}, headers=ORIGIN)
    assert renewed.status_code == 200
    assert renewed.cookies[COOKIE] != response.cookies[COOKIE]

    out = world.client.post("/api/v1/auth/sign-outs", json={}, headers=ORIGIN)
    assert out.status_code == 204
    assert COOKIE not in world.client.cookies
    refused(world.client.post(url, json={}, headers=ORIGIN), 401, "auth.session_ended")


def test_a_foreign_website_cannot_sign_a_browser_in(world: World) -> None:
    sent = world.ask().json()["challenge_id"]
    body = {"challenge_id": sent, "code": world.last_code(), "client": "web"}
    refused(world.client.post("/api/v1/auth/code-sign-ins", json=body), 403, "auth.origin_refused")


def test_signing_out_works_at_once_and_twice(world: World) -> None:
    person, other = world.sign_in(), world.sign_in()
    body = {"refresh_token": person.tokens["refresh_token"]}
    for _ in range(2):
        assert world.client.post("/api/v1/auth/sign-outs", json=body).status_code == 204
    assert person.request("GET", "").status_code == 401
    assert other.request("GET", "").status_code == 200


def test_people_see_and_end_only_their_own_sessions(world: World) -> None:
    phone, tablet = world.sign_in(device_label="Phone"), world.sign_in(device_label="Tablet")
    stranger = world.sign_in("9000000002")
    items = phone.request("GET", "/sessions").json()["items"]
    assert [(i["device_label"], i["is_current"]) for i in items] == [
        ("Tablet", False),
        ("Phone", True),
    ]
    path = f"/sessions/{tablet.tokens['session_id']}/end"
    refused(stranger.request("POST", path), 404, "resource.not_found")
    assert tablet.request("GET", "").status_code == 200
    assert phone.request("POST", path).status_code == 204
    assert tablet.request("GET", "").status_code == 401
    refused(tablet.refresh(), 401, "auth.session_ended")


def test_a_disabled_account_is_shut_out_everywhere(world: World) -> None:
    person = world.sign_in()
    with world.identity.services.database.transaction() as session:
        session.execute(update(UserAccount).values(status="disabled"))
    assert person.request("GET", "").status_code == 401
    refused(person.refresh(), 401, "auth.session_ended")
    world.clock.advance(timedelta(minutes=1))
    challenge = world.ask().json()["challenge_id"]
    refused(world.enter(challenge, world.last_code()), 403, "auth.account_disabled")


def test_the_app_role_checks_only_the_persons_own_session(world: World, app_db: Database) -> None:
    mine, theirs = world.sign_in(), world.sign_in("9000000002")
    authenticator = SessionAuthenticator(world.identity.services.tokens, world.clock)

    def active(user: Person, session_of: Person) -> bool:
        principal = Principal(
            uuid.UUID(user.tokens["user_id"]), uuid.UUID(session_of.tokens["session_id"])
        )
        with app_db.transaction() as session:
            enter_user(session, principal.user_id)
            return authenticator.is_session_active(session, principal)

    assert active(mine, mine)
    assert not active(mine, theirs)
    with app_db.transaction() as session:
        assert session.scalar(select(func.count(UserSession.id))) == 0
        enter_user(session, uuid.UUID(mine.tokens["user_id"]))
        assert session.scalar(select(func.count(UserSession.id))) == 1


# Access tokens


def test_only_our_own_current_tokens_are_accepted(clock: FakeClock) -> None:
    old, new = "o" * 32, "n" * 32
    principal = Principal(uuid.uuid7(), uuid.uuid7())
    before, now = AccessTokens([old]), clock.now()
    token = before.issue(principal, now)
    rotated = AccessTokens([new, old])
    assert rotated.read(token, now) == principal
    assert before.read(rotated.issue(principal, now), now) is None
    assert AccessTokens([new]).read(token, now) is None
    assert before.read(token, now + timedelta(minutes=10)) is None

    header, claims = (
        jwt.get_unverified_header(token),
        jwt.decode(token, options={"verify_signature": False}),
    )
    assert set(claims) == {"iss", "aud", "sub", "sid", "iat", "exp"}
    unsigned = jwt.encode(claims, None, algorithm="none", headers={"kid": header["kid"]})  # type: ignore[arg-type]
    foreign = jwt.encode(claims | {"iss": "console"}, old, headers=header)
    audience = jwt.encode(claims | {"aud": "console"}, old, headers=header)
    nameless = jwt.encode(claims, old)
    for bad in (unsigned, foreign, audience, nameless, "x", ""):
        assert before.read(bad, now) is None


def test_weak_keys_are_refused() -> None:
    for build in (lambda: AccessTokens(["short"]), lambda: FieldCipher(["short"])):
        with pytest.raises(ValueError, match="at least 32"):
            build()
    with pytest.raises(ValueError, match="at least 32"):
        KeyedHash("short")
    with pytest.raises(ValueError, match="at least 32"):
        AccessTokens([])


def test_field_keys_can_be_rotated() -> None:
    old, new = "o" * 32, "n" * 32
    stored = FieldCipher([old]).encrypt("value")
    assert "value" not in stored
    assert FieldCipher([new, old]).decrypt(stored) == "value"


# Contact, password and authenticator


def change_contact(world: World, person: Person, kind: str, value: str) -> Response:
    sent = person.request("POST", "/contact-changes", {"kind": kind, "value": value})
    assert sent.status_code == 202, sent.text
    body = {"challenge_id": sent.json()["challenge_id"], "code": world.last_code()}
    return person.request("POST", "/contact-changes/confirm", body)


def with_password(world: World) -> Person:
    person = world.sign_in()
    assert change_contact(world, person, "email", EMAIL).status_code == 204
    assert person.request("PUT", "/password", {"password": PASSWORD}).status_code == 204
    return person


def password_sign_in(world: World, password: str = PASSWORD, email: str = EMAIL) -> Response:
    response: Response = world.client.post(
        "/api/v1/auth/password-sign-ins",
        json={"email": email, "password": password, "client": "mobile"},
    )
    return response


def test_an_email_can_be_added_and_then_signs_in(world: World) -> None:
    person = world.sign_in()
    other_device = world.sign_in()
    assert change_contact(world, person, "email", "Asha@Example.com").status_code == 204
    assert person.request("GET", "").json()["email"] == EMAIL
    assert world.sign_in(EMAIL, "email").tokens["user_id"] == person.tokens["user_id"]
    assert other_device.request("GET", "").status_code == 401
    alerts = [m for m in world.mailbox.messages if m.template == "contact_changed"]
    assert [m.recipient for m in alerts] == ["+919000000001"]


def test_a_contact_of_another_account_is_refused_only_after_proof(world: World) -> None:
    world.sign_in(EMAIL, "email")
    person = world.sign_in()
    refused(change_contact(world, person, "email", EMAIL), 409, "account.contact_in_use")
    assert person.request("GET", "").json()["email"] is None


def test_a_contact_code_works_only_for_the_person_who_asked(world: World) -> None:
    person, thief = world.sign_in(), world.sign_in("9000000002")
    sent = person.request("POST", "/contact-changes", {"kind": "email", "value": EMAIL}).json()
    body = {"challenge_id": sent["challenge_id"], "code": world.last_code()}
    refused(thief.request("POST", "/contact-changes/confirm", body), 422, "auth.code_refused")
    refused(world.enter(sent["challenge_id"], world.last_code()), 422, "auth.code_refused")
    assert person.request("POST", "/contact-changes/confirm", body).status_code == 204


def test_a_password_signs_in(world: World) -> None:
    person = with_password(world)
    assert person.request("GET", "").json()["has_password"] is True
    signed_in = password_sign_in(world)
    assert signed_in.json()["user_id"] == person.tokens["user_id"]
    wrong, unknown = (
        password_sign_in(world, "not the password"),
        password_sign_in(world, email="nobody@example.com"),
    )
    refused(wrong, 422, "auth.password_refused")
    assert {**wrong.json(), "request_id": ""} == {**unknown.json(), "request_id": ""}


def test_a_new_password_replaces_the_old_one_and_other_sessions(world: World) -> None:
    person = with_password(world)
    other = Person(world.client, password_sign_in(world).json())
    assert person.request("PUT", "/password", {"password": "another long one"}).status_code == 204
    refused(password_sign_in(world), 422, "auth.password_refused")
    assert password_sign_in(world, "another long one").status_code == 200
    assert other.request("GET", "").status_code == 401
    assert person.request("GET", "").status_code == 200
    assert world.mailbox.messages[-1].template == "password_changed"


def test_wrong_passwords_are_limited_but_right_ones_are_not(world: World) -> None:
    with_password(world)
    for _ in range(12):
        assert password_sign_in(world).status_code == 200
    for _ in range(10):
        refused(password_sign_in(world, "guess"), 422, "auth.password_refused")
    refused(password_sign_in(world), 429, "request.too_many")
    world.clock.advance(timedelta(minutes=16))
    assert password_sign_in(world).status_code == 200


def test_bad_passwords_are_refused(world: World, breaches: KnownBreaches) -> None:
    person = world.sign_in()
    refused(person.request("PUT", "/password", {"password": PASSWORD}), 409, "account.email_needed")
    change_contact(world, person, "email", EMAIL)
    refused(person.request("PUT", "/password", {"password": "short"}), 422, "request.invalid")
    breaches.passwords.add(PASSWORD)
    response = person.request("PUT", "/password", {"password": PASSWORD})
    refused(response, 422, "request.invalid")
    assert response.json()["errors"][0]["code"] == "password_breached"
    assert PASSWORD not in response.text


def test_an_old_session_cannot_change_the_account(world: World) -> None:
    person = with_password(world)
    world.clock.advance(timedelta(minutes=11))
    person.tokens = person.refresh().json()
    for method, path, body in (
        ("PUT", "/password", {"password": PASSWORD}),
        ("POST", "/contact-changes", {"kind": "phone", "value": "9000000005"}),
        ("POST", "/authenticator", None),
    ):
        refused(person.request(method, path, body), 401, "auth.step_up_needed")


def add_authenticator(person: Person, clock: FakeClock) -> tuple[pyotp.TOTP, list[str]]:
    begun = person.request("POST", "/authenticator")
    assert begun.status_code == 200, begun.text
    totp = pyotp.TOTP(begun.json()["secret"])
    confirmed = person.request("POST", "/authenticator/confirm", {"code": totp.at(clock.now())})
    assert confirmed.status_code == 200, confirmed.text
    return totp, confirmed.json()["recovery_codes"]


def test_an_authenticator_confirms_the_person(world: World) -> None:
    person = world.sign_in()
    refused(
        person.request("POST", "/step-ups", {"code": "123456"}), 409, "account.no_authenticator"
    )
    totp, codes = add_authenticator(person, world.clock)
    assert len(set(codes)) == 10
    assert person.request("GET", "").json()["has_authenticator"] is True
    used = totp.at(world.clock.now())
    refused(person.request("POST", "/step-ups", {"code": used}), 422, "auth.code_refused")

    # A new sign-in alone is no longer enough for a change to the account.
    fresh = world.sign_in()
    change = ("POST", "/contact-changes", {"kind": "email", "value": EMAIL})
    refused(fresh.request(*change), 401, "auth.step_up_needed")
    refused(fresh.request("POST", "/authenticator/remove"), 401, "auth.step_up_needed")
    code = totp.at(world.clock.now())
    assert fresh.request("POST", "/step-ups", {"code": code}).status_code == 204
    refused(fresh.request("POST", "/authenticator"), 409, "account.authenticator_exists")
    assert fresh.request(*change).status_code == 202
    assert fresh.request("POST", "/authenticator/remove").status_code == 204
    assert fresh.request("GET", "").json()["has_authenticator"] is False
    refused(fresh.request("POST", "/step-ups", {"code": codes[0]}), 409, "account.no_authenticator")


def test_a_recovery_code_works_once(world: World) -> None:
    person = world.sign_in()
    _, codes = add_authenticator(person, world.clock)
    assert person.request("POST", "/step-ups", {"code": codes[0].lower()}).status_code == 204
    assert world.mailbox.messages[-1].template == "recovery_code_used"
    refused(person.request("POST", "/step-ups", {"code": codes[0]}), 422, "auth.code_refused")
    assert person.request("POST", "/step-ups", {"code": codes[1]}).status_code == 204


def test_authenticator_guesses_are_limited(world: World) -> None:
    person = world.sign_in()
    totp, _ = add_authenticator(person, world.clock)
    world.clock.advance(timedelta(minutes=2))
    right = totp.at(world.clock.now())
    near = {totp.at(world.clock.now() + timedelta(seconds=s)) for s in (-30, 0, 30)}
    wrong = next(f"{n:06d}" for n in range(9) if f"{n:06d}" not in near)
    for _ in range(5):
        refused(person.request("POST", "/step-ups", {"code": wrong}), 422, "auth.code_refused")
    refused(person.request("POST", "/step-ups", {"code": right}), 429, "request.too_many")


def test_a_stranger_cannot_use_another_persons_recovery_code(world: World) -> None:
    person, stranger = world.sign_in(), world.sign_in("9000000002")
    _, codes = add_authenticator(person, world.clock)
    add_authenticator(stranger, world.clock)
    refused(stranger.request("POST", "/step-ups", {"code": codes[0]}), 422, "auth.code_refused")


# The list of breached passwords


@pytest.fixture
def breach_list() -> Iterator[tuple[str, list[str]]]:
    seen: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.append(self.path)
            self.send_response(200)
            self.end_headers()
            # The first is SHA-1 of "password". The second is padding.
            self.wfile.write(
                b"1E4C9B93F3F0682250B6CF8331B7EE68FD8:42\r\n" + PADDING.encode() + b":0\r\n"
            )

        def log_message(self, *_: Any) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/range/", seen
    server.shutdown()
    server.server_close()


PADDING = "A" * 35


def test_only_the_start_of_a_hash_leaves_us(breach_list: tuple[str, list[str]]) -> None:
    url, seen = breach_list
    passwords = PwnedPasswords(url)
    assert passwords.contains("password")
    assert not passwords.contains(PASSWORD)
    assert seen[0] == "/range/5BAA6"
    assert all(len(path) == len("/range/") + 5 for path in seen)


def test_an_outage_of_the_list_does_not_block_people() -> None:
    assert not PwnedPasswords("http://127.0.0.1:1/").contains("password")
