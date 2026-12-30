"""What societies tell their members, and what a person may turn off.

A module that has something to tell adds its texts here and passes a key and the values. This module
never learns what a notice or a complaint is.
"""

import enum
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from app.shared.dates import INDIA


class Category(enum.StrEnum):
    """API_AND_INTEGRATIONS.md section 7."""

    EMERGENCY = "emergency"
    GATE = "gate"
    FINANCE = "finance"
    SERVICE = "service"
    COMMUNITY = "community"


# These always reach the phone, at any hour. Nobody can turn them off.
ALWAYS = frozenset({Category.EMERGENCY, Category.GATE})


@dataclass(frozen=True)
class Template:
    category: Category
    title: str
    body: str
    # All that a locked phone shows. It never holds a value, because a push message passes through
    # other companies. The app fetches the rest after sign-in.
    alert: str


TEMPLATES: Mapping[str, Template] = {
    "announcements.notice": Template(
        Category.COMMUNITY, "{title}", "{summary}", "Your society has a new notice."
    ),
    "announcements.service_notice": Template(
        Category.SERVICE, "{title}", "{summary}", "Your society has a notice about a service."
    ),
    "announcements.emergency_notice": Template(
        Category.EMERGENCY,
        "{title}",
        "{summary}",
        "EMERGENCY notice from your society. Open the app now.",
    ),
    "visitors.at_gate": Template(
        Category.GATE,
        "{who} is at the gate",
        "For {flat}. Let them in?",
        "Somebody is at the gate for you. Open the app to answer.",
    ),
    "visitors.came_in": Template(
        Category.SERVICE,
        "{who} came in",
        "On the way to {flat}.",
        "A visitor for your home came in.",
    ),
    "visitors.parcel": Template(
        Category.SERVICE,
        "A parcel is at the gate",
        "The guard keeps it for {flat}.",
        "A parcel waits for you at the gate.",
    ),
}

# What a person can decide about, in the order of the screen: only what is ever sent.
OPTIONAL = tuple(
    category
    for category in Category
    if category not in ALWAYS and any(one.category is category for one in TEMPLATES.values())
)

_NIGHT_BEGINS, _NIGHT_ENDS = time(22), time(7)


def phone_may_ring_at(category: Category, now: datetime, *, urgent: bool) -> datetime:
    """Now, or in the morning. The message is in the app at once in either case."""
    here = now.astimezone(INDIA)
    if urgent or category in ALWAYS or _NIGHT_ENDS <= here.time() < _NIGHT_BEGINS:
        return now
    day = here.date() + timedelta(days=1 if here.time() >= _NIGHT_BEGINS else 0)
    return datetime.combine(day, _NIGHT_ENDS, INDIA)
