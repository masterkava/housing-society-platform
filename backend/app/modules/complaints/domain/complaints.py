"""The life of a complaint: its states, what may follow what, and how long each kind may take."""

import enum
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from app.shared.dates import INDIA


class Category(enum.StrEnum):
    PLUMBING = "plumbing"
    ELECTRICAL = "electrical"
    LIFT = "lift"
    WATER = "water"
    BUILDING = "building"
    CLEANING = "cleaning"
    SECURITY = "security"
    PARKING = "parking"
    NEIGHBOURS = "neighbours"
    OTHER = "other"


class Priority(enum.StrEnum):
    NORMAL = "normal"
    URGENT = "urgent"


class Place(enum.StrEnum):
    # Inside one flat. The household sees it together.
    HOME = "home"
    BUILDING = "building"
    SOCIETY = "society"


class Status(enum.StrEnum):
    OPEN = "open"
    ASSIGNED = "assigned"
    IN_PROGRESS = "in_progress"
    ON_HOLD = "on_hold"
    RESOLVED = "resolved"
    CLOSED = "closed"
    REOPENED = "reopened"


class Outcome(enum.StrEnum):
    DONE = "done"
    DECLINED = "declined"
    WITHDRAWN = "withdrawn"


class Entry(enum.StrEnum):
    """What one line of the timeline says."""

    RAISED = "raised"
    ASSIGNED = "assigned"
    STARTED = "started"
    HELD = "held"
    RESOLVED = "resolved"
    CONFIRMED = "confirmed"
    CLOSED = "closed"
    LAPSED = "lapsed"
    REOPENED = "reopened"
    WITHDRAWN = "withdrawn"
    ESCALATED = "escalated"
    CHANGED = "changed"
    SHARED = "shared"
    COMMENT = "comment"


class Act(enum.StrEnum):
    """What the person who looks at a complaint may do with it now."""

    COMMENT = "comment"
    NOTE = "note"
    CHANGE = "change"
    ASSIGN = "assign"
    START = "start"
    HOLD = "hold"
    RESOLVE = "resolve"
    CLOSE = "close"
    CONFIRM = "confirm"
    REOPEN = "reopen"
    WITHDRAW = "withdraw"
    SHARE = "share"


# Somebody still has to do something about it.
ACTIVE = frozenset(
    {Status.OPEN, Status.ASSIGNED, Status.IN_PROGRESS, Status.ON_HOLD, Status.REOPENED}
)
# Nobody has taken it on yet.
WAITING = frozenset({Status.OPEN, Status.REOPENED})
FINISHED = frozenset({Status.RESOLVED, Status.CLOSED})

# From which state each step is possible. Who may take it is decided elsewhere.
POSSIBLE: Mapping[Act, frozenset[Status]] = {
    Act.COMMENT: ACTIVE | {Status.RESOLVED},
    Act.NOTE: frozenset(Status),
    Act.CHANGE: ACTIVE,
    Act.ASSIGN: ACTIVE,
    Act.START: frozenset({Status.ASSIGNED, Status.ON_HOLD, Status.REOPENED}),
    Act.HOLD: ACTIVE,
    Act.RESOLVE: ACTIVE,
    Act.CLOSE: ACTIVE | {Status.RESOLVED},
    # Also after it closed by itself, so that somebody who was away can still say how it went.
    Act.CONFIRM: FINISHED,
    Act.REOPEN: FINISHED,
    Act.WITHDRAW: ACTIVE,
    Act.SHARE: ACTIVE,
}

# Without an answer, a complaint that was put right is closed after this time.
CONFIRM_WITHIN = timedelta(days=7)
REOPEN_WITHIN = timedelta(days=14)
HOLD_AT_MOST = timedelta(days=180)
PHOTOS = 5


@dataclass(frozen=True)
class Hours:
    """In how many hours a complaint should be put right, before the committee is told."""

    normal: int
    urgent: int

    def of(self, priority: Priority) -> timedelta:
        return timedelta(hours=self.urgent if priority is Priority.URGENT else self.normal)


# Until the society decides otherwise.
USUAL: Mapping[Category, Hours] = {
    Category.PLUMBING: Hours(48, 12),
    Category.ELECTRICAL: Hours(48, 12),
    Category.LIFT: Hours(24, 4),
    Category.WATER: Hours(24, 6),
    Category.BUILDING: Hours(168, 24),
    Category.CLEANING: Hours(48, 12),
    Category.SECURITY: Hours(24, 4),
    Category.PARKING: Hours(72, 12),
    Category.NEIGHBOURS: Hours(168, 24),
    Category.OTHER: Hours(120, 24),
}


def end_of(day: date) -> datetime:
    """The first moment after that day in India."""
    return datetime.combine(day + timedelta(days=1), time(), INDIA)


def reference(year: int, serial: int) -> str:
    return f"C-{year}-{serial:04d}"
