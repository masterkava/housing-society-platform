import enum


class Status(enum.StrEnum):
    DRAFT = "draft"
    # Waits for the owner, when somebody else handed it in.
    SUBMITTED = "submitted"
    UNDER_VERIFICATION = "under_verification"
    INFO_REQUESTED = "info_requested"
    APPROVED = "approved"
    REJECTED = "rejected"
    MOVED_IN = "moved_in"
    # Approved, but nobody came.
    LAPSED = "lapsed"
    WITHDRAWN = "withdrawn"


CHANGEABLE = frozenset({Status.DRAFT, Status.INFO_REQUESTED})
BEFORE_DECISION = CHANGEABLE | {Status.SUBMITTED, Status.UNDER_VERIFICATION}
# What still needs somebody to act.
OPEN = BEFORE_DECISION | {Status.APPROVED}
# Nobody moved in and no household was entered, so the register does not need what they told us.
CAME_TO_NOTHING = frozenset({Status.DRAFT, Status.REJECTED, Status.WITHDRAWN})

NEXT: dict[Status, frozenset[Status]] = {
    Status.DRAFT: frozenset({Status.SUBMITTED, Status.UNDER_VERIFICATION, Status.WITHDRAWN}),
    Status.SUBMITTED: frozenset({Status.UNDER_VERIFICATION, Status.WITHDRAWN}),
    Status.UNDER_VERIFICATION: frozenset(
        {Status.INFO_REQUESTED, Status.APPROVED, Status.REJECTED, Status.WITHDRAWN}
    ),
    Status.INFO_REQUESTED: frozenset({Status.UNDER_VERIFICATION, Status.WITHDRAWN}),
    Status.APPROVED: frozenset({Status.MOVED_IN, Status.LAPSED}),
}


def may_follow(now: Status, then: Status) -> bool:
    return then in NEXT.get(now, frozenset())


class CheckKind(enum.StrEnum):
    """What the office looks at before a tenant is approved. The same for every society so far."""

    IDENTITY = "identity"
    AGREEMENT = "agreement"
    POLICE = "police"


class CheckState(enum.StrEnum):
    PENDING = "pending"
    DONE = "done"
    # Not needed here, for a stated reason.
    WAIVED = "waived"
