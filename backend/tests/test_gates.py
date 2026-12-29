"""Each automated check must fail for a deliberately bad change. Isolation is in test_catalogue."""

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from app.entrypoints import composition
from scripts.contracts import ROOT, differences
from tests.conftest import BACKEND

MODULES = sorted(p.name for p in (BACKEND / "app/modules").iterdir() if (p / "public").is_dir())


def lint_imports(folder: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["lint-imports", "--no-cache"], cwd=folder, capture_output=True, text=True, check=False
    )


@pytest.fixture
def copy(tmp_path: Path) -> Path:
    shutil.copytree(BACKEND / "app", tmp_path / "app")
    shutil.copy(BACKEND / "pyproject.toml", tmp_path)
    return tmp_path


def test_the_module_boundaries_hold(copy: Path) -> None:
    result = lint_imports(copy)
    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize(
    ("file", "bad_import", "contract"),
    [
        (
            "modules/system/application/read_job.py",
            "from app.modules.audit.infrastructure.tables import AuditRecord",
            "Only the public part of audit",
        ),
        ("modules/audit/public/__init__.py", "import app.modules.system.public", "Layers"),
        ("core/clock.py", "import app.modules.audit.public", "Layers"),
        ("shared/pagination.py", "import sqlalchemy", "Domain code has no framework"),
        ("modules/system/application/read_job.py", "import celery", "Only entry points know"),
    ],
)
def test_a_forbidden_import_is_refused(
    copy: Path, file: str, bad_import: str, contract: str
) -> None:
    target = copy / "app" / file
    target.write_text(f"{target.read_text()}\n{bad_import}\n")
    result = lint_imports(copy)
    assert result.returncode == 1
    broken = [line for line in result.stdout.splitlines() if "BROKEN" in line]
    assert any(contract in line for line in broken), result.stdout


def test_every_module_is_covered_by_the_boundary_rules() -> None:
    settings = (BACKEND / "pyproject.toml").read_text()
    for module in MODULES:
        assert f'"app.modules.{module}",' in settings
        for part in ("domain", "application", "infrastructure", "api"):
            if (BACKEND / "app/modules" / module / part).is_dir():
                assert f'"app.modules.{module}.{part}"' in settings, (module, part)


def test_the_committed_contracts_match_the_code() -> None:
    assert differences(ROOT) == []


def test_an_uncommitted_contract_change_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shutil.copytree(ROOT, tmp_path, dirs_exist_ok=True)
    api = tmp_path / "openapi/society-api.json"
    api.write_text(api.read_text().replace("next_cursor", "next_page"))
    (tmp_path / "events/core.job_requested.v1.json").unlink()
    assert differences(tmp_path) == [
        "events/core.job_requested.v1.json",
        "openapi/society-api.json",
    ]
    assert composition


def remove_operation(api: dict[str, Any]) -> None:
    del api["paths"]["/api/v1/societies/{society_id}/jobs/{job_id}"]


def remove_response_field(api: dict[str, Any]) -> None:
    job = api["components"]["schemas"]["JobView"]
    del job["properties"]["status"]
    job["required"].remove("status")


def add_optional_parameter(api: dict[str, Any]) -> None:
    operation = api["paths"]["/api/v1/societies/{society_id}/audit-records"]["get"]
    operation["parameters"].append({"name": "actor", "in": "query", "schema": {"type": "string"}})


def add_response_field(api: dict[str, Any]) -> None:
    job = api["components"]["schemas"]["JobView"]
    job["properties"]["added"] = {"type": "string"}
    job["required"].append("added")


@pytest.mark.skipif(
    shutil.which("oasdiff") is None and "CI" not in os.environ, reason="oasdiff is not installed"
)
@pytest.mark.parametrize(
    ("change", "breaking"),
    [
        (remove_operation, True),
        (remove_response_field, True),
        (add_optional_parameter, False),
        (add_response_field, False),
    ],
)
def test_a_breaking_api_change_is_refused(
    tmp_path: Path, change: Callable[[dict[str, Any]], None], breaking: bool
) -> None:
    before = ROOT / "openapi/society-api.json"
    api = json.loads(before.read_text())
    change(api)
    after = tmp_path / "after.json"
    after.write_text(json.dumps(api))
    result = subprocess.run(
        [
            *("oasdiff", "breaking", "--fail-on", "ERR"),
            *("--severity-levels", str(ROOT / "oasdiff-levels.txt"), str(before), str(after)),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == (1 if breaking else 0), result.stdout + result.stderr
