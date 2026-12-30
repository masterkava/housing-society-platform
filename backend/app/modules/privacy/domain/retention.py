"""What may be deleted by itself, and how early. No database, no clock."""

import enum
from collections.abc import Mapping
from datetime import datetime, time, timedelta

from app.shared.dates import INDIA


class OldKind(enum.StrEnum):
    VISITORS = "visitors"
    # Maids, cooks and drivers: when they came, and for whom they worked.
    HELPERS = "helpers"
    INCIDENTS = "incidents"
    # Tenants who were refused, withdrawn or never handed in.
    APPLICATIONS = "applications"
    MESSAGES = "messages"
    # Answers kept for a repeated tap.
    TECHNICAL = "technical"


class RuleStatus(enum.StrEnum):
    PROPOSED = "proposed"
    ACTIVE = "active"
    REFUSED = "refused"
    STOPPED = "stopped"
    # Another number of days took its place.
    REPLACED = "replaced"


# PO-23. The database holds the same limit.
LEAST_DAYS, MOST_DAYS = 365, 3650

# Starting points for the lawyer. Nothing follows from them until two people have decided.
SUGGESTED_DAYS: Mapping[OldKind, int] = {
    OldKind.VISITORS: 365,
    OldKind.HELPERS: 365,
    OldKind.INCIDENTS: 1095,
    OldKind.APPLICATIONS: 365,
    OldKind.MESSAGES: 365,
    OldKind.TECHNICAL: 365,
}

# When few people use the app.
AT_NIGHT = time(2, 30)


def next_night(now: datetime) -> datetime:
    """Always the night after today, so a decision made at noon or at one o'clock leaves time."""
    return datetime.combine(now.astimezone(INDIA).date() + timedelta(days=1), AT_NIGHT, INDIA)
