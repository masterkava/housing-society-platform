"""Reads PostgreSQL's own catalogue and reports every table that breaks the isolation rules."""

from typing import Any

from sqlalchemy import Connection, MetaData, text

from app.core.database import DataClass
from app.entrypoints.provision_database import ROLES, RUNTIME_ROLES

OUR_SCHEMAS = "n.nspname !~ '^(pg_|information_schema$|migration$)'"
OWN_USER = "({0} = ( SELECT core.current_user_id() AS current_user_id))"
ISOLATED = "(society_id = ( SELECT core.current_society_id() AS current_society_id))"

NAMED_PERSON = {
    OWN_USER.format("user_account_id"),
    "(contact_hash = ANY (( SELECT core.current_contact_hashes() AS current_contact_hashes)::text[]))",
}
PERSON_COLUMNS = {"user_account_id", "contact_hash"}


def problems(connection: Connection, metadata: MetaData) -> list[str]:
    found: list[str] = []
    registered = {table.fullname: table for table in metadata.tables.values()}
    tables = _rows(
        connection,
        f"""
        SELECT c.oid, n.nspname || '.' || c.relname AS name, c.relrowsecurity AND
               c.relforcerowsecurity AS forced, pg_get_userbyid(c.relowner) AS owner
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE c.relkind IN ('r', 'p') AND {OUR_SCHEMAS}
        """,
    )
    society_tables = {
        name
        for name, table in registered.items()
        if table.info.get("data_class") in (DataClass.SOCIETY, DataClass.BRIDGE)
    }
    found += [f"{name}: registered but missing" for name in registered.keys() - _names(tables)]
    for table in tables:
        name = table["name"]
        if name not in registered or "data_class" not in registered[name].info:
            found.append(f"{name}: no data class")
            continue
        if not table["forced"]:
            found.append(f"{name}: row-level security is not forced")
        if table["owner"] != "migrator":
            found.append(f"{name}: owned by {table['owner']}")
        policies = _rows(
            connection,
            """
            SELECT polname, polcmd::text AS command, polpermissive AS permissive, polroles = '{0}' AS everyone,
                   ARRAY(SELECT rolname::text FROM pg_roles WHERE oid = ANY(polroles)) AS roles,
                   pg_get_expr(polqual, polrelid) AS using_rule,
                   pg_get_expr(polwithcheck, polrelid) AS check_rule
            FROM pg_policy WHERE polrelid = :oid
            """,
            oid=table["oid"],
        )
        if not policies:
            found.append(f"{name}: no policy")
        columns = {
            row["attname"]: row["attnotnull"]
            for row in _rows(
                connection,
                "SELECT attname, attnotnull FROM pg_attribute"
                " WHERE attrelid = :oid AND attnum > 0 AND NOT attisdropped",
                oid=table["oid"],
            )
        }
        kind = registered[name].info["data_class"]
        if kind is DataClass.PLATFORM_ABOUT_SOCIETY and "society_id" not in columns:
            found.append(f"{name}: no society_id")
        if kind is DataClass.PLATFORM and "society_id" in columns:
            found.append(f"{name}: a platform table must not have society_id")
        if kind is DataClass.USER:
            found += _user_problems(name, columns, policies)
        if kind is DataClass.BRIDGE:
            found += _bridge_problems(name, policies)
        if kind not in (DataClass.SOCIETY, DataClass.BRIDGE):
            found += [
                f"{name}: policy {policy['polname']} applies to every role"
                for policy in policies
                if policy["everyone"]
            ]
            continue
        if columns.get("society_id") is not True:
            found.append(f"{name}: society_id is missing or can be null")
        if kind is DataClass.SOCIETY and [
            (p["command"], p["permissive"], p["using_rule"], p["check_rule"]) for p in policies
        ] != [("*", True, ISOLATED, ISOLATED)]:
            found.append(f"{name}: does not have exactly the standard isolation policy")
        found += _key_problems(connection, table["oid"], name, columns, society_tables, kind)
    return found + _role_problems(connection)


def _bridge_problems(name: str, policies: list[dict[str, Any]]) -> list[str]:
    """The application only: the current society, and for reading the person whom a row names."""
    found: list[str] = []
    isolated = 0
    for policy in policies:
        rules = (policy["using_rule"], policy["check_rule"])
        if policy["command"] == "*" and rules == (ISOLATED, ISOLATED):
            isolated += 1
        elif policy["command"] != "r" or policy["using_rule"] not in NAMED_PERSON:
            found.append(f"{name}: policy {policy['polname']} shows more than the named person")
        if policy["roles"] != ["app"]:
            found.append(f"{name}: policy {policy['polname']} is not only for the application")
    if isolated != 1:
        found.append(f"{name}: does not have the isolation policy")
    return found


def _user_problems(
    name: str, columns: dict[str, bool], policies: list[dict[str, Any]]
) -> list[str]:
    """Only the identity role, and the application for the row of the person who is signed in."""
    found: list[str] = []
    key = "id" if name == "identity.user_account" else "user_account_id"
    if key not in columns:
        found.append(f"{name}: no {key}")
    if "society_id" in columns:
        found.append(f"{name}: a user table must not have society_id")
    for policy in policies:
        own = policy["using_rule"] == OWN_USER.format(key) and policy["command"] == "r"
        if policy["roles"] != ["identity"] and not (policy["roles"] == ["app"] and own):
            found.append(f"{name}: policy {policy['polname']} shows more than the own user")
    return found


def _key_problems(
    connection: Connection,
    oid: int,
    name: str,
    columns: dict[str, bool],
    society_tables: set[str],
    kind: DataClass,
) -> list[str]:
    found: list[str] = []
    indexes = _rows(
        connection,
        """
        SELECT i.indexrelid::regclass::text AS name, i.indisprimary, i.indisunique,
               ARRAY(SELECT a.attname::text FROM unnest(i.indkey) WITH ORDINALITY k(num, pos)
                     JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = k.num
                     ORDER BY k.pos) AS columns
        FROM pg_index i WHERE i.indrelid = :oid
        """,
        oid=oid,
    )
    if "id" in columns and not any(
        index["indisunique"] and index["columns"] == ["society_id", "id"] for index in indexes
    ):
        found.append(f"{name}: no unique key on (society_id, id)")
    for index in indexes:
        only_id = index["indisprimary"] and index["columns"] == ["id"]
        by_person = kind is DataClass.BRIDGE and index["columns"][0] in PERSON_COLUMNS
        if not only_id and not by_person and index["columns"][:1] != ["society_id"]:
            found.append(f"{name}: index {index['name']} does not start with society_id")
    for key in _rows(
        connection,
        """
        SELECT conname, n.nspname || '.' || c.relname AS parent,
               ARRAY(SELECT a.attname::text FROM unnest(conkey) WITH ORDINALITY k(num, pos)
                     JOIN pg_attribute a ON a.attrelid = conrelid AND a.attnum = k.num
                     ORDER BY k.pos) AS child_columns,
               ARRAY(SELECT a.attname::text FROM unnest(confkey) WITH ORDINALITY k(num, pos)
                     JOIN pg_attribute a ON a.attrelid = confrelid AND a.attnum = k.num
                     ORDER BY k.pos) AS parent_columns
        FROM pg_constraint JOIN pg_class c ON c.oid = confrelid
             JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE contype = 'f' AND conrelid = :oid
        """,
        oid=oid,
    ):
        pairs = zip(key["child_columns"], key["parent_columns"], strict=True)
        if key["parent"] in society_tables and ("society_id", "society_id") not in pairs:
            found.append(f"{name}: foreign key {key['conname']} does not include society_id")
    return found


def _role_problems(connection: Connection) -> list[str]:
    checks = {
        "role {0} can bypass row-level security": (
            "SELECT rolname FROM pg_roles WHERE rolname = ANY(:roles)"
            " AND (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb)"
        ),
        "run-time role {0} owns a table, sequence or view": (
            "SELECT DISTINCT pg_get_userbyid(relowner) FROM pg_class"
            " WHERE pg_get_userbyid(relowner) = ANY(:runtime)"
        ),
        "run-time role {0} is a member of another role": (
            "SELECT DISTINCT member::regrole::text FROM pg_auth_members"
            " WHERE member::regrole::text = ANY(:runtime)"
        ),
        "run-time role {0} may create objects": (
            "SELECT DISTINCT r.rolname FROM pg_roles r, pg_namespace n"
            " WHERE r.rolname = ANY(:runtime) AND n.nspname !~ '^pg_'"
            " AND has_schema_privilege(r.oid, n.oid, 'CREATE')"
        ),
        "unknown role {0} has rights on our tables": (
            "SELECT DISTINCT g.grantee FROM information_schema.table_privileges g"
            " WHERE g.table_schema !~ '^(pg_|information_schema$|migration$)'"
            " AND g.grantee <> ALL(:roles)"
        ),
        "function {0} runs with its owner's rights": (
            "SELECT p.oid::regprocedure::text FROM pg_proc p"
            f" JOIN pg_namespace n ON n.oid = p.pronamespace WHERE p.prosecdef AND {OUR_SCHEMAS}"
        ),
        "view {0} runs with its owner's rights": (
            "SELECT c.oid::regclass::text FROM pg_class c"
            f" JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind = 'v' AND {OUR_SCHEMAS}"
            " AND NOT coalesce(c.reloptions @> ARRAY['security_invoker=true'], false)"
        ),
        "materialized view {0} cannot be isolated": (
            "SELECT c.oid::regclass::text FROM pg_class c"
            f" JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind = 'm' AND {OUR_SCHEMAS}"
        ),
    }
    parameters = {"roles": list(ROLES), "runtime": list(RUNTIME_ROLES)}
    return [
        message.format(value)
        for message, query in checks.items()
        for value in connection.execute(
            text(query), {k: v for k, v in parameters.items() if f":{k}" in query}
        ).scalars()
    ]


def _rows(connection: Connection, query: str, **parameters: Any) -> list[dict[str, Any]]:
    return [dict(row) for row in connection.execute(text(query), parameters).mappings()]


def _names(rows: list[dict[str, Any]]) -> set[str]:
    return {row["name"] for row in rows}
