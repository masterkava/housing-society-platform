import os

from alembic import context
from sqlalchemy import create_engine

import app.entrypoints.composition  # noqa: F401  # registers every table
from app.core.database import Base

VERSION_SCHEMA = "migration"
url = context.config.attributes.get("url") or os.environ["HSP_MIGRATION_DATABASE_URL"]


def include_name(name: str | None, type_: str, _: object) -> bool:
    return type_ != "schema" or name not in (None, "public", VERSION_SCHEMA)


engine = create_engine(url, hide_parameters=True)
with engine.connect() as connection:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        version_table_schema=VERSION_SCHEMA,
        include_schemas=True,
        include_name=include_name,
        compare_server_default=True,
    )
    with context.begin_transaction():
        # A migration must not queue behind, and then block, the running application.
        connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
        context.run_migrations()
engine.dispose()
