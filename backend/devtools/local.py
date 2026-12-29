"""Runs a process with the synthetic users of `local_access`.

python -m devtools.local api
python -m devtools.local worker
"""

import sys

import uvicorn

from app.core.config import load_settings
from app.entrypoints import api, worker
from devtools.local_access import LocalAccess


def main() -> None:
    if load_settings().environment not in ("local", "ci"):
        sys.exit("Only for local work and CI")
    access = LocalAccess()
    match sys.argv[1:]:
        case ["api", *host]:
            application = api.build(authenticator=access, access=access)
            uvicorn.run(
                application, host=host[0] if host else "127.0.0.1", port=8000, log_config=None
            )
        case ["worker"]:
            worker.run("society", access=access)
        case _:
            sys.exit("Usage: python -m devtools.local api|worker")


if __name__ == "__main__":
    main()
