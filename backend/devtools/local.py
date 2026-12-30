"""Runs a process for local work, with synthetic users and without any outside provider.

python -m devtools.local api
python -m devtools.local platform-api
python -m devtools.local seed
python -m devtools.local worker

Uploaded files are kept in HSP_LOCAL_FILES, or in a temporary folder.

Reads HSP_ENVIRONMENT, HSP_DATABASE_URL, HSP_IDENTITY_DATABASE_URL for the API and the seed,
and HSP_PLATFORM_DATABASE_URL for the seed.
"""

import os
import sys

import uvicorn
from pydantic import SecretStr

from app.core.config import PlatformApiSettings
from app.entrypoints import api, platform_api, worker
from devtools.local_files import local_files
from devtools.local_messages import LocalMailbox, LocalPhones, show_messages
from devtools.local_seed import seed
from devtools.local_settings import FAKE_KEYS, local_settings
from devtools.local_staff_issuer import CLIENT_ID, ISSUER, staff_issuer


class NoBreaches:
    def contains(self, password: str) -> bool:
        return False


def run_api(host: str) -> None:
    mailbox, files = LocalMailbox(), local_files()
    application = api.build(
        local_settings(
            "local", os.environ["HSP_DATABASE_URL"], os.environ["HSP_IDENTITY_DATABASE_URL"]
        ),
        providers=mailbox.providers(),
        breached=NoBreaches(),
        files=files.storage(),
    )
    files.serve(application)
    show_messages(application, mailbox)
    uvicorn.run(application, host=host, port=8000, log_config=None)


def run_platform_api(host: str) -> None:
    application = platform_api.build(
        PlatformApiSettings(
            environment="local",
            database_url=SecretStr(os.environ["HSP_DATABASE_URL"]),
            staff_issuer=ISSUER,
            staff_client_id=CLIENT_ID,
            staff_keys_url="http://127.0.0.1:8001/local/staff-sign-in/keys",
            field_encryption_keys=FAKE_KEYS["field_encryption_keys"],
            lookup_hash_key=FAKE_KEYS["lookup_hash_key"],
        )
    )
    application.include_router(staff_issuer())
    uvicorn.run(application, host=host, port=8001, log_config=None)


def main() -> None:
    if os.environ.get("HSP_ENVIRONMENT") not in ("local", "ci"):
        sys.exit("Only for local work and CI")
    match sys.argv[1:]:
        case ["api", *host]:
            run_api(host[0] if host else "127.0.0.1")
        case ["platform-api", *host]:
            run_platform_api(host[0] if host else "127.0.0.1")
        case ["worker"]:
            worker.run("society", [LocalPhones()])
        case ["seed"]:
            seed(
                local_settings(
                    "local", os.environ["HSP_DATABASE_URL"], os.environ["HSP_IDENTITY_DATABASE_URL"]
                ),
                os.environ["HSP_PLATFORM_DATABASE_URL"],
                local_files(),
            )
        case _:
            sys.exit("Usage: python -m devtools.local api|platform-api|worker|seed")


if __name__ == "__main__":
    main()
