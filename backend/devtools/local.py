"""Runs a process for local work, with synthetic users and without any outside provider.

python -m devtools.local api
python -m devtools.local seed

Reads HSP_ENVIRONMENT, HSP_DATABASE_URL, HSP_IDENTITY_DATABASE_URL for the API and the seed,
and HSP_PLATFORM_DATABASE_URL for the seed.
"""

import os
import sys

import uvicorn

from app.entrypoints import api
from devtools.local_messages import LocalMailbox, show_messages
from devtools.local_seed import seed
from devtools.local_settings import local_settings


class NoBreaches:
    def contains(self, password: str) -> bool:
        return False


def run_api(host: str) -> None:
    mailbox = LocalMailbox()
    application = api.build(
        local_settings(
            "local", os.environ["HSP_DATABASE_URL"], os.environ["HSP_IDENTITY_DATABASE_URL"]
        ),
        providers=mailbox.providers(),
        breached=NoBreaches(),
    )
    show_messages(application, mailbox)
    uvicorn.run(application, host=host, port=8000, log_config=None)


def main() -> None:
    if os.environ.get("HSP_ENVIRONMENT") not in ("local", "ci"):
        sys.exit("Only for local work and CI")
    match sys.argv[1:]:
        case ["api", *host]:
            run_api(host[0] if host else "127.0.0.1")
        case ["seed"]:
            seed(
                local_settings(
                    "local", os.environ["HSP_DATABASE_URL"], os.environ["HSP_IDENTITY_DATABASE_URL"]
                ),
                os.environ["HSP_PLATFORM_DATABASE_URL"],
            )
        case _:
            sys.exit("Usage: python -m devtools.local api|seed")


if __name__ == "__main__":
    main()
