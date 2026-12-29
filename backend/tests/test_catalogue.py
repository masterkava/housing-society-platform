"""Every table has a data class and its protection, and the check notices when one does not."""

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Column, Engine, MetaData, Table, Uuid

import app.entrypoints.composition  # noqa: F401
from app.core.database import Base, DataClass, data_class
from tests.catalogue import problems
from tests.conftest import BACKEND, role_url

ISOLATION = (
    "CREATE POLICY society_isolation ON core.sample"
    " USING (society_id = (SELECT core.current_society_id()))"
    " WITH CHECK (society_id = (SELECT core.current_society_id()));"
)
FORCED = (
    "ALTER TABLE core.sample ENABLE ROW LEVEL SECURITY;"
    "ALTER TABLE core.sample FORCE ROW LEVEL SECURITY;"
)
GOOD_TABLE = (
    "CREATE TABLE core.sample (id uuid PRIMARY KEY, society_id uuid NOT NULL,"
    " UNIQUE (society_id, id));"
)


def test_the_real_schema_has_no_problems(migrator: Engine) -> None:
    with migrator.connect() as connection:
        assert problems(connection, Base.metadata) == []


def test_the_models_match_the_migrations(database_name: str) -> None:
    config = Config(str(BACKEND / "alembic.ini"))
    config.attributes["url"] = role_url("migrator", database_name)
    command.check(config)


def metadata_with_sample(info: dict[str, DataClass]) -> MetaData:
    metadata = MetaData()
    for table in Base.metadata.tables.values():
        table.to_metadata(metadata)
    Table("sample", metadata, Column("id", Uuid), schema="core", info=info)
    return metadata


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (GOOD_TABLE + FORCED + ISOLATION, None),
        (GOOD_TABLE + ISOLATION, "row-level security is not forced"),
        (GOOD_TABLE + FORCED, "no policy"),
        (
            GOOD_TABLE
            + FORCED
            + ISOLATION
            + "CREATE POLICY extra ON core.sample FOR SELECT USING (true);",
            "standard isolation policy",
        ),
        (
            "CREATE TABLE core.sample (id uuid PRIMARY KEY, society_id uuid,"
            " UNIQUE (society_id, id));" + FORCED + ISOLATION,
            "society_id is missing or can be null",
        ),
        (
            "CREATE TABLE core.sample (id uuid PRIMARY KEY, society_id uuid NOT NULL);"
            + FORCED
            + ISOLATION,
            "no unique key on (society_id, id)",
        ),
        (
            "CREATE TABLE core.sample (id uuid PRIMARY KEY, society_id uuid NOT NULL,"
            " job_id uuid REFERENCES core.job (id), UNIQUE (society_id, id));" + FORCED + ISOLATION,
            "does not include society_id",
        ),
        (
            GOOD_TABLE + FORCED + ISOLATION + "CREATE VIEW core.peek AS SELECT * FROM core.sample;",
            "view core.peek runs with its owner's rights",
        ),
        (
            GOOD_TABLE
            + FORCED
            + ISOLATION
            + "CREATE FUNCTION core.peek() RETURNS int LANGUAGE sql SECURITY DEFINER RETURN 1;",
            "function core.peek() runs with its owner's rights",
        ),
        (
            GOOD_TABLE + FORCED + ISOLATION + "GRANT SELECT ON core.sample TO PUBLIC;",
            "unknown role PUBLIC",
        ),
    ],
)
def test_a_bad_society_table_is_reported(
    migrator: Engine, change: str, expected: str | None
) -> None:
    metadata = metadata_with_sample(data_class(DataClass.SOCIETY))
    with migrator.connect() as connection:
        connection.exec_driver_sql(change)
        found = problems(connection, metadata)
        connection.rollback()
    if expected is None:
        assert found == []
    else:
        assert any(expected in problem for problem in found), found


def test_a_table_without_a_data_class_is_reported(migrator: Engine) -> None:
    with migrator.connect() as connection:
        connection.exec_driver_sql(GOOD_TABLE + FORCED + ISOLATION)
        unregistered = problems(connection, Base.metadata)
        unclassified = problems(connection, metadata_with_sample({}))
        connection.rollback()
    assert unregistered == unclassified == ["core.sample: no data class"]


def test_a_bridge_table_that_shows_other_people_is_reported(migrator: Engine) -> None:
    metadata = metadata_with_sample(data_class(DataClass.BRIDGE))
    good = (
        "CREATE TABLE core.sample (id uuid PRIMARY KEY, society_id uuid NOT NULL,"
        " user_account_id uuid, UNIQUE (society_id, id));"
        + FORCED
        + ISOLATION.replace("ON core.sample", "ON core.sample TO app")
        + "CREATE POLICY own ON core.sample FOR SELECT TO app"
        " USING (user_account_id = (SELECT core.current_user_id()));"
    )
    with migrator.connect() as connection:
        connection.exec_driver_sql(good)
        assert problems(connection, metadata) == []
        connection.exec_driver_sql(
            "CREATE POLICY wide ON core.sample FOR SELECT TO app USING (true);"
            "CREATE POLICY change ON core.sample FOR UPDATE TO app"
            " USING (user_account_id = (SELECT core.current_user_id()))"
        )
        assert sorted(problems(connection, metadata)) == [
            "core.sample: policy change shows more than the named person",
            "core.sample: policy wide shows more than the named person",
        ]
        connection.rollback()


def test_a_user_table_that_shows_other_people_is_reported(migrator: Engine) -> None:
    metadata = metadata_with_sample(data_class(DataClass.USER))
    good = (
        "CREATE TABLE core.sample (id uuid PRIMARY KEY, user_account_id uuid);"
        + FORCED
        + "CREATE POLICY own ON core.sample FOR SELECT TO app"
        " USING (user_account_id = (SELECT core.current_user_id()));"
    )
    with migrator.connect() as connection:
        connection.exec_driver_sql(good)
        assert problems(connection, metadata) == []
        connection.exec_driver_sql("CREATE POLICY wide ON core.sample TO app USING (true)")
        assert problems(connection, metadata) == [
            "core.sample: policy wide shows more than the own user"
        ]
        connection.rollback()
