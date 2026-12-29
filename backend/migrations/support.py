"""Helpers that every migration uses, so that protection is never written by hand."""

import re
import uuid
from collections.abc import Mapping, Sequence

from alembic import op
from sqlalchemy import Connection, text

_NAME = re.compile(r"^[a-z_]+(\.[a-z_]+)?$")


def _checked(name: str) -> str:
    if not _NAME.match(name):
        raise ValueError(name)
    return name


def force_row_security(table: str) -> None:
    op.execute(f"ALTER TABLE {_checked(table)} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_checked(table)} FORCE ROW LEVEL SECURITY")


_EDITED = """
    version integer NOT NULL,
    created_at timestamptz NOT NULL,
    created_by uuid,
    updated_at timestamptz NOT NULL,
    updated_by uuid,
"""


_DATED = """
    period daterange NOT NULL,
    created_at timestamptz NOT NULL,
    created_by uuid,
    superseded_at timestamptz,
"""


def create_dated_table(table: str, definition: str) -> None:
    """A class S table whose rows hold for a period. Only the period's end and the mark of a
    correction ever change."""
    short = _checked(table).partition(".")[2]
    create_society_table(
        table,
        f"{_DATED} {definition}, CONSTRAINT ck_{short}_period CHECK (NOT isempty(period))",
    )
    op.execute(f"GRANT UPDATE (period, superseded_at) ON {table} TO app")


def create_society_table(
    table: str, definition: str, *, app_may: str = "SELECT, INSERT", edited: str | None = None
) -> None:
    """A class S table with its key and protection. `edited` lists the columns that may change."""
    short = _checked(table).partition(".")[2]
    op.execute(
        f"CREATE TABLE {table} (id uuid CONSTRAINT pk_{short} PRIMARY KEY,"
        f" society_id uuid NOT NULL, {_EDITED if edited is not None else ''} {definition},"
        f" CONSTRAINT uq_{short}_society_id_id UNIQUE (society_id, id))"
    )
    protect_society_table(table, app_may=app_may)
    if edited is not None:
        op.execute(f"GRANT UPDATE (version, updated_at, updated_by, {edited}) ON {table} TO app")


def protect_society_table(table: str, *, app_may: str) -> None:
    """Class S: any role sees only the current society, and none at all without a context."""
    force_row_security(table)
    op.execute(
        f"CREATE POLICY society_isolation ON {_checked(table)}"
        " USING (society_id = (SELECT core.current_society_id()))"
        " WITH CHECK (society_id = (SELECT core.current_society_id()))"
    )
    op.execute(f"GRANT {app_may} ON {table} TO app")


def protect_user_table(
    table: str, *, identity_may: str, app_may: str | None = None, key: str = "user_account_id"
) -> None:
    """Class U: the identity role, and the application only for the person who is signed in."""
    force_row_security(table)
    op.execute(
        f"CREATE POLICY identity_all ON {_checked(table)} TO identity"
        " USING (true) WITH CHECK (true)"
    )
    op.execute(f"GRANT {identity_may} ON {table} TO identity")
    if app_may is not None:
        op.execute(
            f"CREATE POLICY own_user ON {table} FOR SELECT TO app"
            f" USING ({_checked(key)} = (SELECT core.current_user_id()))"
        )
        op.execute(f"GRANT {app_may} ON {table} TO app")


def protect_bridge_table(table: str, *, app_may: str, named_person: str) -> None:
    """Class B: the current society, and for reading also the person that the row names."""
    force_row_security(table)
    op.execute(
        f"CREATE POLICY society_isolation ON {_checked(table)} TO app"
        " USING (society_id = (SELECT core.current_society_id()))"
        " WITH CHECK (society_id = (SELECT core.current_society_id()))"
    )
    op.execute(f"CREATE POLICY named_person ON {table} FOR SELECT TO app USING ({named_person})")
    op.execute(f"GRANT {app_may} ON {table} TO app")


def protect_platform_table(table: str, *, platform_may: str) -> None:
    """Class P that is not plain reference data: the platform role only."""
    force_row_security(table)
    op.execute(
        f"CREATE POLICY platform_only ON {_checked(table)} TO platform"
        " USING (true) WITH CHECK (true)"
    )
    op.execute(f"GRANT {platform_may} ON {table} TO platform")


class BackfillMismatch(RuntimeError):
    pass


class OrphanRows(RuntimeError):
    pass


def backfill(connection: Connection, statement: str, expected: Mapping[uuid.UUID, int]) -> None:
    """Runs a data change once per society and compares the row counts with the expected ones.

    Forced row-level security applies to the migrator too. Without a society, an UPDATE changes
    nothing and still reports success, so the count is the only proof that it worked.
    """
    for society_id, rows in expected.items():
        _enter(connection, society_id)
        changed = connection.execute(text(statement)).rowcount
        if changed != rows:
            raise BackfillMismatch(f"Society {society_id}: expected {rows} rows, changed {changed}")


def require_no_orphans(
    connection: Connection,
    *,
    child: str,
    child_column: str,
    parent: str,
    society_ids: Sequence[uuid.UUID],
) -> None:
    """Run before validating a foreign key.

    PostgreSQL's own validation is subject to forced row-level security and can miss orphans.
    """
    query = text(  # names are checked, and never come from outside the migration
        f"SELECT count(*) FROM {_checked(child)} c WHERE c.{_checked(child_column)} IS NOT NULL"
        f" AND NOT EXISTS (SELECT 1 FROM {_checked(parent)} p"
        f" WHERE p.society_id = c.society_id AND p.id = c.{child_column})"
    )
    for society_id in society_ids:
        _enter(connection, society_id)
        orphans = connection.execute(query).scalar_one()
        if orphans:
            raise OrphanRows(f"Society {society_id}: {orphans} rows of {child} have no {parent}")


def _enter(connection: Connection, society_id: uuid.UUID) -> None:
    connection.execute(
        text("SELECT set_config('app.society_id', :value, true)"), {"value": str(society_id)}
    )
