"""Drives the running stack from outside: request, outbox, relay, queue, worker, result."""

import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from typing import Any

from devtools.local_access import GREEN_PARK, LAKE_VIEW

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"


def send(method: str, path: str, token: str | None = None, body: object = None) -> tuple[int, Any]:
    headers = {"Idempotency-Key": str(uuid.uuid4()), "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(  # noqa: S310  # a fixed http address
        f"{BASE}{path}",
        method=method,
        headers=headers,
        data=None if body is None else json.dumps(body).encode(),
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310
            content = response.read()
            return response.status, json.loads(content) if content else None
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def call(method: str, path: str, token: str | None, society: uuid.UUID) -> tuple[int, Any]:
    return send(method, f"/api/v1/societies/{society}{path}", token)


def sign_in(email: str) -> dict[str, Any]:
    """The way a person does it. The code is read from the local mailbox."""
    status, sent = send("POST", "/api/v1/auth/codes", body={"kind": "email", "value": email})
    expect("a code is sent", status, 202)
    messages = send("GET", "/local/messages")[1]
    code = next(m["text"].split()[0] for m in messages if m["recipient"] == email)
    status, tokens = send(
        "POST",
        "/api/v1/auth/code-sign-ins",
        body={"challenge_id": sent["challenge_id"], "code": code, "client": "mobile"},
    )
    expect("the code signs in", status, 200)
    return dict(tokens)


def expect(label: str, actual: object, wanted: object) -> None:
    if actual != wanted:
        sys.exit(f"FAILED {label}: expected {wanted}, got {actual}")
    print(f"ok  {label}")


def main() -> None:
    asha, bimal = sign_in("asha@example.com"), sign_in("bimal@example.com")
    token = asha["access_token"]
    expect("no token is refused", call("GET", "/audit-records", None, GREEN_PARK)[0], 401)
    for society in (GREEN_PARK, LAKE_VIEW):
        status, job = call("POST", "/system-checks", token, society)
        expect("a check is accepted", status, 202)
        deadline = time.monotonic() + 30
        while job["status"] == "queued" and time.monotonic() < deadline:
            time.sleep(0.5)
            job = call("GET", f"/jobs/{job['id']}", token, society)[1]
        expect(
            "the worker finished it",
            (job["status"], job["result"]),
            ("succeeded", {"isolation": "ok"}),
        )
        other = LAKE_VIEW if society == GREEN_PARK else GREEN_PARK
        expect(
            "the other society cannot see it",
            call("GET", f"/jobs/{job['id']}", token, other)[0],
            404,
        )
    expect(
        "a non-member sees nothing",
        call("GET", "/audit-records", bimal["access_token"], GREEN_PARK)[0],
        404,
    )
    status, _ = send(
        "POST", "/api/v1/auth/sign-outs", body={"refresh_token": asha["refresh_token"]}
    )
    expect("signing out is accepted", status, 204)
    expect("and works at once", call("GET", "/audit-records", token, GREEN_PARK)[0], 401)


if __name__ == "__main__":
    main()
