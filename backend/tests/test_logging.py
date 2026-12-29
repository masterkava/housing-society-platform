import json
import logging
import uuid

import pytest

from app.core.logging import (
    REDACTED,
    add_to_log_context,
    configure_logging,
    get_logger,
    scrub,
    start_log_context,
)


@pytest.mark.parametrize(
    "text",
    [
        "9876543210",
        "+91 98765 43210",
        "asha@example.com",
        "Bearer abc.def.ghi",
        "eyJhbGciOi.eyJzdWIi.c2lnbmF0dXJl",
        "postgresql://app:hunter2@db",
        "DETAIL:  Key (phone)=(A-101 Asha) already exists.",
    ],
)
def test_personal_data_and_secrets_are_scrubbed(text: str) -> None:
    result = scrub(f"before {text}" if not text.startswith("DETAIL") else text)
    assert REDACTED in result
    for secret in ("98765", "asha@", "abc.def", "c2lnbmF0dXJl", "hunter2", "Asha"):
        assert secret not in result


def test_ids_and_amounts_survive_scrubbing() -> None:
    for text in (str(uuid.uuid7()), "9876543210-aaaa", "1700000000.123", "4500.00"):
        assert scrub(text) == text


def test_log_lines_are_json_with_context_and_without_secrets(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("INFO")
    society_id = uuid.uuid7()
    start_log_context(request_id="request-1")
    add_to_log_context(society_id=society_id)
    get_logger("test").info("login", phone="9876543210", nested={"email": "a@b.co"}, count=3)
    logging.getLogger("library").warning("call from %s", "9876543210")
    try:
        raise ValueError("bad phone 9876543210")
    except ValueError:
        get_logger("test").exception("failed")
    first, second, third = map(json.loads, capsys.readouterr().out.splitlines())
    assert first["phone"] == first["nested"]["email"] == REDACTED
    assert (first["count"], first["event"], first["level"]) == (3, "login", "info")
    for line in (first, second, third):
        assert (line["request_id"], line["society_id"]) == ("request-1", str(society_id))
    assert "98765" not in second["event"]
    assert third["error_type"] == "builtins.ValueError"
    assert "98765" not in json.dumps(third)
