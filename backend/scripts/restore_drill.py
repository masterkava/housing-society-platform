"""Restores a backup of the local database onto a new, empty server and proves that it is usable.

    python -m scripts.restore_drill

Needs Docker and the running Compose stack. See docs/runbooks/restore-database.md.
"""

import subprocess
import sys
import time
import uuid

import psycopg
from psycopg import sql
from sqlalchemy import create_engine

import app.entrypoints.composition  # noqa: F401  # registers every table
from app.core.database import Base
from app.entrypoints.provision_database import ROLES, provision
from tests.catalogue import problems

SOURCE = "hsp-postgres-1"
SOURCE_URL = "postgresql://postgres:local-admin@127.0.0.1:55432/hsp"
PORT = 55433
TARGET_ADMIN = f"postgresql://postgres:local-admin@127.0.0.1:{PORT}/postgres"
TARGET_URL = f"postgresql://postgres:local-admin@127.0.0.1:{PORT}/hsp"
PASSWORDS = {role: f"local-{role}" for role in ROLES}


def docker(*arguments: str, stdin: bytes | None = None) -> bytes:
    result = subprocess.run(["docker", *arguments], input=stdin, capture_output=True, check=False)
    if result.returncode:
        sys.exit(f"docker {arguments[0]} failed: {result.stderr.decode()}")
    return result.stdout


def fingerprints(url: str) -> dict[str, tuple[int, str]]:
    """Row count and content hash of every table."""
    found = {}
    with psycopg.connect(url) as connection:
        for table in Base.metadata.sorted_tables:
            row = connection.execute(
                sql.SQL(
                    "SELECT count(*), md5(coalesce(string_agg(t::text, '|' ORDER BY t::text), ''))"
                    " FROM {} t"
                ).format(sql.Identifier(*table.fullname.split(".")))
            ).fetchone()
            assert row is not None  # noqa: S101  # an aggregate always returns a row
            found[table.fullname] = (row[0], row[1])
    return found


def visible_events(society_id: str | None) -> int:
    url = TARGET_URL.replace("postgres:local-admin", f"app:{PASSWORDS['app']}")
    with psycopg.connect(url) as connection:
        if society_id:
            connection.execute("SELECT set_config('app.society_id', %s, true)", [society_id])
        row = connection.execute("SELECT count(*) FROM core.outbox_event").fetchone()
        return int(row[0]) if row else 0


def main() -> None:
    before = fingerprints(SOURCE_URL)
    with psycopg.connect(SOURCE_URL) as connection:
        events = connection.execute(
            "SELECT society_id::text, count(*) FROM core.outbox_event GROUP BY 1"
        ).fetchall()
    if len(events) < 2:
        sys.exit("Run the smoke test first, so that at least two societies have data to restore")

    started = time.monotonic()
    backup = docker("exec", SOURCE, "pg_dump", "-U", "postgres", "-Fc", "hsp")
    image = docker("inspect", "-f", "{{.Config.Image}}", SOURCE).decode().strip()
    server = f"hsp-restore-{uuid.uuid4().hex[:8]}"
    docker("run", "-d", "--name", server, "-e", "POSTGRES_PASSWORD=local-admin",
           "-p", f"127.0.0.1:{PORT}:5432", image)  # fmt: skip
    try:
        for _ in range(60):
            try:
                psycopg.connect(TARGET_ADMIN, connect_timeout=2).close()
                break
            except psycopg.OperationalError:
                time.sleep(0.5)
        # Roles and passwords are not part of a database backup.
        provision(TARGET_ADMIN, "hsp", PASSWORDS)
        docker("exec", "-i", server, "pg_restore", "-U", "postgres", "-d", "hsp",
               "--clean", "--if-exists", "--exit-on-error", stdin=backup)  # fmt: skip
        seconds = time.monotonic() - started

        if fingerprints(TARGET_URL) != before:
            sys.exit("FAILED: the restored rows differ from the original")
        engine = create_engine(TARGET_URL.replace("postgresql://", "postgresql+psycopg://"))
        with engine.connect() as target:
            if found := problems(target, Base.metadata):
                sys.exit(f"FAILED: protection was not restored: {found}")
        engine.dispose()
        if visible_events(None) != 0 or any(visible_events(s) != n for s, n in events):
            sys.exit("FAILED: isolation does not work on the restored database")
    finally:
        docker("rm", "-f", "-v", server)
    rows = sum(count for count, _ in before.values())
    print(
        f"Restored {len(before)} tables and {rows} rows ({len(backup)} bytes) onto a new server in"
        f" {seconds:.1f} s. Rows, roles, policies and isolation are intact."
    )


if __name__ == "__main__":
    main()
