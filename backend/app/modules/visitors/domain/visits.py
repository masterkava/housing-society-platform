"""What can happen at a gate. No database, no clock."""

import enum
from collections.abc import Mapping


class VisitKind(enum.StrEnum):
    GUEST = "guest"
    DELIVERY = "delivery"
    CAB = "cab"
    # Repairs, installations and the like.
    SERVICE = "service"
    # Fire brigade, ambulance, police. Never kept waiting.
    EMERGENCY = "emergency"


class VisitStatus(enum.StrEnum):
    WAITING = "waiting"
    # Nobody answered in time, or nobody in the flat has the app.
    UNANSWERED = "unanswered"
    APPROVED = "approved"
    # The household wants its parcel to stay with the guard.
    KEEP_PARCEL = "keep_parcel"
    REFUSED = "refused"
    AT_GATE = "at_gate"
    INSIDE = "inside"
    LEFT = "left"
    COLLECTED = "collected"
    # Went away without coming in.
    GONE = "gone"


class EntryBasis(enum.StrEnum):
    """Why somebody came in, or did not."""

    RESIDENT = "resident"
    PASS = "pass"  # noqa: S105  # not a password
    # What the household decided for all deliveries.
    CHOICE = "choice"
    # The guard's word for what somebody told them. These are shown to the office.
    CALLED = "called"
    SUPERVISOR = "supervisor"
    # The guard took a parcel that nobody answered for.
    GUARD = "guard"
    # For the society itself and not for a flat.
    SOCIETY = "society"
    EMERGENCY = "emergency"


OVERRIDES = frozenset({EntryBasis.CALLED, EntryBasis.SUPERVISOR})
ANSWERABLE = frozenset({VisitStatus.WAITING, VisitStatus.UNANSWERED})
OVER = frozenset({VisitStatus.LEFT, VisitStatus.COLLECTED, VisitStatus.GONE})
OPEN = frozenset(VisitStatus) - OVER

# What a guard may record. Coming in without an answer has rules of its own.
NEXT: Mapping[VisitStatus, frozenset[VisitStatus]] = {
    VisitStatus.WAITING: frozenset(
        {VisitStatus.INSIDE, VisitStatus.AT_GATE, VisitStatus.GONE},
    ),
    VisitStatus.UNANSWERED: frozenset(
        {VisitStatus.INSIDE, VisitStatus.AT_GATE, VisitStatus.GONE},
    ),
    VisitStatus.APPROVED: frozenset(
        {VisitStatus.INSIDE, VisitStatus.AT_GATE, VisitStatus.GONE},
    ),
    VisitStatus.KEEP_PARCEL: frozenset({VisitStatus.AT_GATE, VisitStatus.GONE}),
    VisitStatus.REFUSED: frozenset({VisitStatus.GONE}),
    VisitStatus.INSIDE: frozenset({VisitStatus.LEFT}),
    VisitStatus.AT_GATE: frozenset({VisitStatus.COLLECTED}),
}


def may_follow(now: VisitStatus, then: VisitStatus) -> bool:
    return then in NEXT.get(now, frozenset())


class NoAnswer(enum.StrEnum):
    """What the society wants when a flat does not answer. Silence is never an approval."""

    CALL = "call"
    SUPERVISOR = "supervisor"
    REFUSE = "refuse"


def override_by(rule: NoAnswer, *, was_asked: bool) -> EntryBasis | None:
    """How a guard may let somebody in without an answer in the app, or None.

    A flat where nobody has the app can always be called. Otherwise it could never have a guest.
    """
    if rule is NoAnswer.CALL or not was_asked:
        return EntryBasis.CALLED
    return EntryBasis.SUPERVISOR if rule is NoAnswer.SUPERVISOR else None


class DeliveryChoice(enum.StrEnum):
    ASK = "ask"
    LET_IN = "let_in"
    LEAVE_AT_GATE = "leave_at_gate"


class GateAnswer(enum.StrEnum):
    LET_IN = "let_in"
    LEAVE_AT_GATE = "leave_at_gate"
    REFUSE = "refuse"


class PassStatus(enum.StrEnum):
    ISSUED = "issued"
    USED = "used"
    CANCELLED = "cancelled"


class IncidentKind(enum.StrEnum):
    STRANGER = "stranger"
    THEFT = "theft"
    DAMAGE = "damage"
    QUARREL = "quarrel"
    ACCIDENT = "accident"
    FIRE_OR_GAS = "fire_or_gas"
    OTHER = "other"


def who(kind: str, name: str | None, company: str | None) -> str:
    """How messages call the visitor."""
    if name and company:
        return f"{name} from {company}"
    if name or company:
        return name or company or ""
    return {"delivery": "A delivery", "cab": "A cab", "emergency": "An emergency service"}.get(
        kind, "A visitor"
    )
