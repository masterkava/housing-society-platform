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
    "assets.contract_ending": Template(
        Category.SERVICE,
        "A maintenance contract ends on {day}",
        "{covers}, with {company}. Renew it, or close it if it is no longer needed.",
        "A maintenance contract of your society ends soon.",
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
    "visitors.helper_came": Template(
        Category.SERVICE, "{who} came in", "At the gate at {time}.", "Your daily help came in."
    ),
    "visitors.helper_proposed": Template(
        Category.SERVICE,
        "Does {who} work for you?",
        "The office wrote it down for {flat}. Please answer in the app.",
        "The office has a question about your daily help.",
    ),
    "visitors.helper_ended": Template(
        Category.SERVICE,
        "{who} is no longer let in",
        "The office took them off the list of daily help. Ask the office why.",
        "Something changed about your daily help.",
    ),
    "billing.bill_issued": Template(
        Category.FINANCE,
        "{name} for {span}",
        "{flat}. {what}",
        "Your society sent you a new bill.",
    ),
    "payments.receipt_given": Template(
        Category.FINANCE,
        "Receipt for {amount}",
        "{what}",
        "Your society gave you a receipt.",
    ),
    "complaints.raised": Template(
        Category.SERVICE,
        "New complaint {reference}",
        "{title}. {where}.",
        "A complaint is waiting for the office.",
    ),
    "complaints.recorded": Template(
        Category.SERVICE,
        "The office wrote down your complaint",
        "{reference}: {title}. {where}.",
        "The office wrote down a complaint for you.",
    ),
    "complaints.given": Template(
        Category.SERVICE,
        "{reference} was given to you",
        "{title}. {where}.",
        "A complaint was given to you.",
    ),
    "complaints.assigned": Template(
        Category.SERVICE,
        "{reference}: somebody looks after it",
        "{title}. {who} looks after it.",
        "Your complaint is being looked after.",
    ),
    "complaints.started": Template(
        Category.SERVICE,
        "{reference}: work has begun",
        "{title}",
        "Work on your complaint has begun.",
    ),
    "complaints.held": Template(
        Category.SERVICE,
        "{reference} has to wait",
        "{title}. Expected by {day}. {note}",
        "Your complaint has to wait.",
    ),
    "complaints.resolved": Template(
        Category.SERVICE,
        "{reference}: is it put right?",
        "{title}. Please say whether it is solved.",
        "Your complaint was dealt with. Is it solved?",
    ),
    "complaints.declined": Template(
        Category.SERVICE,
        "{reference} was closed",
        "{title}. {note}",
        "Your complaint was closed.",
    ),
    "complaints.comment": Template(
        Category.SERVICE,
        "New message about {reference}",
        "{title}",
        "There is a new message about a complaint.",
    ),
    "complaints.reopened": Template(
        Category.SERVICE,
        "{reference} was opened again",
        "{title}. {note}",
        "A complaint was opened again.",
    ),
    "complaints.withdrawn": Template(
        Category.SERVICE,
        "{reference} was withdrawn",
        "{title}",
        "A complaint was withdrawn.",
    ),
    "complaints.escalated": Template(
        Category.SERVICE,
        "{reference} is late",
        "{title}. {where}. It should have been put right by now.",
        "A complaint is late.",
    ),
    "complaints.shared": Template(
        Category.SERVICE,
        "A complaint about your flat",
        "{title}. {where}.",
        "A complaint about your flat was shared with you.",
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
