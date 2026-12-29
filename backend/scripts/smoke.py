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


def call(method: str, path: str, token: str | None, society: uuid.UUID) -> tuple[int, Any]:
    headers = {"Idempotency-Key": str(uuid.uuid4())}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(  # noqa: S310  # a fixed http address
        f"{BASE}/api/v1/societies/{society}{path}", method=method, headers=headers
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def expect(label: str, actual: object, wanted: object) -> None:
    if actual != wanted:
        sys.exit(f"FAILED {label}: expected {wanted}, got {actual}")
    print(f"ok  {label}")


def main() -> None:
    expect("no token is refused", call("GET", "/audit-records", None, GREEN_PARK)[0], 401)
    for society in (GREEN_PARK, LAKE_VIEW):
        status, job = call("POST", "/system-checks", "asha", society)
        expect("a check is accepted", status, 202)
        deadline = time.monotonic() + 30
        while job["status"] == "queued" and time.monotonic() < deadline:
            time.sleep(0.5)
            job = call("GET", f"/jobs/{job['id']}", "asha", society)[1]
        expect(
            "the worker finished it",
            (job["status"], job["result"]),
            ("succeeded", {"isolation": "ok"}),
        )
        other = LAKE_VIEW if society == GREEN_PARK else GREEN_PARK
        expect(
            "the other society cannot see it",
            call("GET", f"/jobs/{job['id']}", "asha", other)[0],
            404,
        )
    expect("a non-member sees nothing", call("GET", "/audit-records", "bimal", GREEN_PARK)[0], 404)


if __name__ == "__main__":
    main()
