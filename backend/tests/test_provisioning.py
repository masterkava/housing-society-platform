"""A managed service such as RDS gives us an administrator that is not a superuser."""

import uuid

import psycopg
from psycopg import sql
from sqlalchemy import create_engine, make_url, text

from app.entrypoints.provision_database import provision
from tests.conftest import ADMIN_URL, PASSWORDS, migrate, role_url


def test_the_design_works_without_a_superuser_and_can_be_repeated() -> None:
    suffix = uuid.uuid4().hex[:12]
    role, database = f"hsp_test_admin_{suffix}", f"hsp_test_{suffix}"
    limited_url = make_url(ADMIN_URL).set(username=role, password="limited")
    url = limited_url.render_as_string(hide_password=False)
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        admin.execute(
            sql.SQL("CREATE ROLE {} LOGIN CREATEDB CREATEROLE PASSWORD 'limited'").format(
                sql.Identifier(role)
            )
        )
        # Roles exist for the whole test server, so this administrator must be given them.
        for name in PASSWORDS:
            admin.execute(
                sql.SQL("GRANT {} TO {} WITH ADMIN OPTION").format(
                    sql.Identifier(name), sql.Identifier(role)
                )
            )
        try:
            for _ in range(2):
                provision(url, database, PASSWORDS)
                migrate(database)
            engine = create_engine(role_url("app", database))
            with engine.connect() as connection:
                assert connection.scalar(text("SELECT count(*) FROM core.job")) == 0
            engine.dispose()
        finally:
            admin.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(database))
            )
            admin.execute(sql.SQL("DROP OWNED BY {}").format(sql.Identifier(role)))
            admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
