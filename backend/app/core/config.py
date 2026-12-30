from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Settings of one process. Each process gets the database credential of its own role only."""

    model_config = SettingsConfigDict(env_prefix="HSP_", extra="ignore")

    # No default: a deployment that forgets to say what it is must not start as "local".
    environment: Literal["local", "ci", "staging", "production"]
    database_url: SecretStr
    redis_url: SecretStr = SecretStr("redis://localhost:6379/0")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # FastAPI runs handlers on up to 40 threads. Extra threads wait for a connection.
    database_pool_size: int = 10
    database_pool_timeout_seconds: float = 5.0


class SocietyWorkerSettings(Settings):
    # The one role that may delete (ADR-053).
    retention_database_url: SecretStr


class ContactSettings(Settings):
    """Keys for phone numbers and addresses, the same in every process that handles them."""

    # The first key encrypts. The others still decrypt, which allows a rotation.
    field_encryption_keys: list[SecretStr] = Field(min_length=1)
    lookup_hash_key: SecretStr


class ApiSettings(ContactSettings):
    """What only the society API needs. No key has a default, so a missing one stops the start."""

    identity_database_url: SecretStr
    # The first key signs. The others are still accepted.
    access_token_keys: list[SecretStr] = Field(min_length=1)
    # Browser addresses that may use the refresh cookie, for example https://app.example.in
    web_origins: list[str] = []
    # Codes cost money. The first number raises an alarm, the second stops sending for the hour.
    codes_per_hour_alarm: int = 500
    codes_per_hour_stop: int = 5000


class PlatformApiSettings(ContactSettings):
    """What only the platform API needs. Our own staff sign in at the company identity provider."""

    staff_issuer: str
    staff_client_id: str
    staff_keys_url: str


def load_platform_api_settings() -> PlatformApiSettings:
    return PlatformApiSettings()


def load_society_worker_settings() -> SocietyWorkerSettings:
    return SocietyWorkerSettings()


def load_settings() -> Settings:
    return Settings()


def load_api_settings() -> ApiSettings:
    return ApiSettings()
