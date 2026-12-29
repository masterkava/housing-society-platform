"""Adds one of our own people to the platform console. Run by an administrator.

    python -m app.entrypoints.add_staff <subject> <display name> <role>

`subject` is the `sub` value of the person at the company identity provider. Needs the settings
of a process with the `platform` database role.
"""

import sys

from app.core.clock import SystemClock
from app.core.config import load_settings
from app.core.database import Database
from app.modules.platform.application.staff import add_staff


def main() -> None:
    if len(sys.argv) != 4:
        sys.exit("Usage: python -m app.entrypoints.add_staff <subject> <display name> <role>")
    subject, display_name, role = sys.argv[1:]
    database = Database(load_settings().database_url.get_secret_value(), process="add-staff")
    database.require_role("platform")
    try:
        with database.transaction() as session:
            add_staff(session, SystemClock(), subject=subject, display_name=display_name, role=role)
    except ValueError as error:
        sys.exit(str(error))
    finally:
        database.close()
    print("Added")


if __name__ == "__main__":
    main()
