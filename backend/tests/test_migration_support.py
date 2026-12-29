"""Data changes under forced row-level security (DATABASE_DESIGN.md section 8)."""

import uuid

import pytest
from sqlalchemy import Connection, Engine, text

from migrations.support import BackfillMismatch, OrphanRows, backfill, require_no_orphans

TABLES = """
    CREATE TABLE core.parent (id uuid PRIMARY KEY, society_id uuid NOT NULL,
                              label text, UNIQUE (society_id, id));
    CREATE TABLE core.child (id uuid PRIMARY KEY, society_id uuid NOT NULL, parent_id uuid);
    ALTER TABLE core.parent ENABLE ROW LEVEL SECURITY;
    ALTER TABLE core.parent FORCE ROW LEVEL SECURITY;
    ALTER TABLE core.child ENABLE ROW LEVEL SECURITY;
    ALTER TABLE core.child FORCE ROW LEVEL SECURITY;
    CREATE POLICY p ON core.parent USING (society_id = core.current_society_id());
    CREATE POLICY p ON core.child USING (society_id = core.current_society_id());
"""
FILL = "UPDATE core.parent SET label = 'x' WHERE label IS NULL"


def enter(connection: Connection, society_id: uuid.UUID | str) -> None:
    connection.execute(
        text("SELECT set_config('app.society_id', :v, true)"), {"v": str(society_id)}
    )


def add_family(connection: Connection, society_id: uuid.UUID, *, orphan: bool = False) -> None:
    enter(connection, society_id)
    values = {"p": uuid.uuid7(), "c": uuid.uuid7(), "s": society_id}
    connection.execute(text("INSERT INTO core.parent (id, society_id) VALUES (:p, :s)"), values)
    if orphan:
        values["p"] = uuid.uuid7()
    connection.execute(text("INSERT INTO core.child VALUES (:c, :s, :p)"), values)


def test_a_backfill_checks_its_row_counts(
    migrator: Engine, society_a: uuid.UUID, society_b: uuid.UUID
) -> None:
    with migrator.connect() as connection:
        connection.exec_driver_sql(TABLES)
        add_family(connection, society_a)
        add_family(connection, society_b)
        enter(connection, "")
        # The trap: without a society the update "succeeds" and changes nothing.
        assert connection.execute(text(FILL)).rowcount == 0
        with pytest.raises(BackfillMismatch):
            backfill(connection, FILL, {society_a: 1, society_b: 2})
        connection.rollback()

        connection.exec_driver_sql(TABLES)
        add_family(connection, society_a)
        add_family(connection, society_b)
        backfill(connection, FILL, {society_a: 1, society_b: 1})
        connection.rollback()


def test_an_orphan_is_found_although_postgresql_misses_it(
    migrator: Engine, society_a: uuid.UUID, society_b: uuid.UUID
) -> None:
    with migrator.connect() as connection:
        connection.exec_driver_sql(TABLES)
        add_family(connection, society_a)
        add_family(connection, society_b, orphan=True)

        def check(*societies: uuid.UUID) -> None:
            require_no_orphans(
                connection,
                child="core.child",
                child_column="parent_id",
                parent="core.parent",
                society_ids=societies,
            )

        check(society_a)
        with pytest.raises(OrphanRows):
            check(society_a, society_b)

        # When this starts to fail, PostgreSQL has fixed the validation gap. Celebrate, then
        # remove the workaround.
        enter(connection, "")
        connection.exec_driver_sql("""
            ALTER TABLE core.child ADD CONSTRAINT child_parent
            FOREIGN KEY (society_id, parent_id) REFERENCES core.parent (society_id, id) NOT VALID;
            ALTER TABLE core.child VALIDATE CONSTRAINT child_parent;
        """)
        connection.rollback()
