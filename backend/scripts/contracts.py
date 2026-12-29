"""Writes or checks the committed API and event contracts.

python -m scripts.contracts write
python -m scripts.contracts check
"""

import json
import sys
from pathlib import Path
from typing import Any

from app.core.access import DenyAll
from app.core.clock import SystemClock
from app.core.database import Database
from app.core.http import ApiServices
from app.entrypoints import platform_api
from app.entrypoints.api import build_identity, create_app
from app.entrypoints.composition import build_access, build_catalogue, build_vault
from app.modules.access.api.dependencies import AccessHttp
from app.modules.people.public import link_joined_person
from app.modules.platform.api.dependencies import PlatformServices
from app.modules.platform.application.staff_tokens import StaffTokens
from devtools.local import NoBreaches
from devtools.local_settings import local_settings

ROOT = Path(__file__).resolve().parents[2] / "contracts"


def current() -> dict[str, dict[str, Any]]:
    clock, deny = SystemClock(), DenyAll()
    # The engine connects lazily, so no database is needed here.
    database = Database("postgresql+psycopg://", process="contracts")
    settings = local_settings("local", "", "")
    identity = build_identity(settings, database, clock, {}, NoBreaches())
    app = create_app(
        ApiServices(database, deny, deny, clock),
        identity,
        AccessHttp(build_access(clock), build_vault(settings), link_joined_person),
    )
    tokens = StaffTokens(issuer="", audience="", find_key=lambda _: "")
    platform = platform_api.create_app(
        PlatformServices(database, tokens, build_vault(settings), clock)
    )
    catalogue = build_catalogue(clock)
    events = {name: event.payload for name, (event, _) in catalogue.society.items()}
    events |= {name: event.payload for name, (event, _) in catalogue.platform.items()}
    return {
        "openapi/platform-api.json": platform.openapi(),
        "openapi/society-api.json": app.openapi(),
        **{f"events/{name}.json": payload.model_json_schema() for name, payload in events.items()},
    }


def differences(root: Path) -> list[str]:
    expected = {name: render(content) for name, content in current().items()}
    committed = {str(path.relative_to(root)): path.read_text() for path in root.rglob("*.json")}
    return sorted(
        name
        for name in expected.keys() | committed.keys()
        if expected.get(name) != committed.get(name)
    )


def render(content: dict[str, Any]) -> str:
    return json.dumps(content, indent=2, ensure_ascii=False) + "\n"


def main() -> None:
    match sys.argv[1:]:
        case ["write"]:
            for name, content in current().items():
                path = ROOT / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(render(content))
        case ["check"]:
            if changed := differences(ROOT):
                sys.exit(
                    "The code and the committed contracts differ: "
                    + ", ".join(changed)
                    + "\nRun `make contracts` and review the change."
                )
        case _:
            sys.exit("Usage: python -m scripts.contracts write|check")


if __name__ == "__main__":
    main()
