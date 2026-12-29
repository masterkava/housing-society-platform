"""Settings for local work, tests and contract generation. Every key here is public and fake."""

from typing import Any, Literal

from pydantic import SecretStr

from app.core.config import ApiSettings

FAKE_KEYS: dict[str, Any] = {
    "access_token_keys": [SecretStr("fake-fake-fake-fake-fake-fake-access")],
    "field_encryption_keys": [SecretStr("fake-fake-fake-fake-fake-fake-fields")],
    "lookup_hash_key": SecretStr("fake-fake-fake-fake-fake-fake-lookup"),
    "web_origins": ["http://localhost:5173"],
}


def local_settings(
    environment: Literal["local", "ci"], database_url: str, identity_database_url: str
) -> ApiSettings:
    return ApiSettings(
        environment=environment,
        database_url=SecretStr(database_url),
        identity_database_url=SecretStr(identity_database_url),
        **FAKE_KEYS,
    )
