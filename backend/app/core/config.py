from typing import Literal

from pydantic import SecretStr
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


def load_settings() -> Settings:
    return Settings()
