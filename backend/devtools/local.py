"""Runs a process for local work, with synthetic users and without any outside provider.

python -m devtools.local api
python -m devtools.local worker

Reads HSP_ENVIRONMENT, HSP_DATABASE_URL and, for the API, HSP_IDENTITY_DATABASE_URL.
"""

import os
import sys

import uvicorn

from app.entrypoints import api, worker
from devtools.local_access import LocalAccess, add_local_users
from devtools.local_messages import LocalMailbox, show_messages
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
        access=LocalAccess(),
        providers=mailbox.providers(),
        breached=NoBreaches(),
    )
    add_local_users(application.state.identity.services)
    show_messages(application, mailbox)
    uvicorn.run(application, host=host, port=8000, log_config=None)


def main() -> None:
    if os.environ.get("HSP_ENVIRONMENT") not in ("local", "ci"):
        sys.exit("Only for local work and CI")
    match sys.argv[1:]:
        case ["api", *host]:
            run_api(host[0] if host else "127.0.0.1")
        case ["worker"]:
            worker.run("society", access=LocalAccess())
        case _:
            sys.exit("Usage: python -m devtools.local api|worker")


if __name__ == "__main__":
    main()
