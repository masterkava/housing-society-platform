"""Creates the database, its roles and their passwords. Run by an administrator, not by the app.

    python -m app.entrypoints.provision_database

Reads HSP_ADMIN_DATABASE_URL (an administrator's address of the server's `postgres` database),
HSP_DATABASE_NAME, and one HSP_PASSWORD_<ROLE> for each role. It can be repeated safely, and
repeating it with new passwords rotates them.
"""

import os
import sys
from collections.abc import Mapping

import psycopg
from psycopg import sql

OWNER = "migrator"
# ADR-028. Later phases add their own roles together with the first table that needs them.
RUNTIME_ROLES = ("app", "identity", "relay", "platform", "retention")
ROLES = (OWNER, *RUNTIME_ROLES)


def provision(admin_url: str, database: str, passwords: Mapping[str, str]) -> None:
    name = sql.Identifier(database)
    with psycopg.connect(admin_url, autocommit=True) as admin:
        # Roles belong to the whole server. Two runs at once would collide.
        admin.execute("SELECT pg_advisory_lock(hashtext('hsp-provision'))")
        for role in ROLES:
            identifier = sql.Identifier(role)
            if not admin.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [role]).fetchone():
                admin.execute(sql.SQL("CREATE ROLE {}").format(identifier))
            # Superuser and BYPASSRLS can be changed only by a real superuser, which a managed
            # service does not give us. New roles have neither, and this is verified below.
            admin.execute(
                sql.SQL("ALTER ROLE {} LOGIN NOCREATEDB NOCREATEROLE PASSWORD {}").format(
                    identifier, sql.Literal(passwords[role])
                )
            )
            if role != OWNER:
                for setting, value in (
                    ("statement_timeout", "30s"),
                    ("lock_timeout", "10s"),
                    ("idle_in_transaction_session_timeout", "60s"),
                ):
                    admin.execute(
                        sql.SQL("ALTER ROLE {} SET {} = {}").format(
                            identifier, sql.Identifier(setting), sql.Literal(value)
                        )
                    )
        unsafe = admin.execute(
            "SELECT rolname FROM pg_roles WHERE rolname = ANY(%s) AND (rolsuper OR rolbypassrls)",
            [list(ROLES)],
        ).fetchall()
        if unsafe:
            raise RuntimeError(f"These roles can bypass row-level security: {unsafe}")
        if not admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", [database]).fetchone():
            admin.execute(sql.SQL("CREATE DATABASE {}").format(name))
        admin.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(name))
        admin.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                name, sql.SQL(", ").join(map(sql.Identifier, ROLES))
            )
        )
        admin.execute(
            sql.SQL("GRANT CREATE ON DATABASE {} TO {}").format(name, sql.Identifier(OWNER))
        )
    with psycopg.connect(admin_url, dbname=database, autocommit=True) as admin:
        admin.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
        # Holds only Alembic's version table.
        admin.execute(sql.SQL("GRANT {} TO CURRENT_USER").format(sql.Identifier(OWNER)))
        admin.execute(
            sql.SQL("CREATE SCHEMA IF NOT EXISTS migration AUTHORIZATION {}").format(
                sql.Identifier(OWNER)
            )
        )


def main() -> None:
    try:
        admin_url = os.environ["HSP_ADMIN_DATABASE_URL"]
        database = os.environ["HSP_DATABASE_NAME"]
        passwords = {role: os.environ[f"HSP_PASSWORD_{role.upper()}"] for role in ROLES}
    except KeyError as missing:
        sys.exit(f"Missing environment variable {missing}")
    provision(admin_url, database, passwords)
    print(f"Database '{database}' is ready with roles: {', '.join(ROLES)}")


if __name__ == "__main__":
    main()
