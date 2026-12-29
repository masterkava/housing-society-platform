"""Limits and lifetimes from RBAC_SECURITY.md section 5."""

import enum
from dataclasses import dataclass
from datetime import timedelta

CODE_LIFETIME = timedelta(minutes=5)
CODE_ATTEMPTS = 5
RESEND_AFTER = timedelta(seconds=30)

ACCESS_TOKEN_LIFETIME = timedelta(minutes=10)
# A phone on a poor network may repeat a refresh because the first answer was lost.
REFRESH_GRACE = timedelta(seconds=30)
# How long a sign-in or a second factor counts as recent.
STEP_UP_LIFETIME = timedelta(minutes=10)

# An operator may give a surrendered Indian number to somebody else after 90 days.
NUMBER_TRUSTED_FOR = timedelta(days=90)

RECOVERY_CODES = 10
PASSWORD_MIN_LENGTH = 10
PASSWORD_MAX_LENGTH = 128


class ClientKind(enum.StrEnum):
    MOBILE = "mobile"
    WEB = "web"


SESSION_IDLE = {ClientKind.MOBILE: timedelta(days=30), ClientKind.WEB: timedelta(hours=12)}


class AttemptKind(enum.StrEnum):
    CODE_REQUEST = "code_request"
    PASSWORD = "password"  # noqa: S105  # the name of a limit
    SECOND_FACTOR = "second_factor"


@dataclass(frozen=True)
class Limit:
    window: timedelta
    per_subject: int
    # Generous, because Indian mobile networks put many people behind one address.
    per_address: int


LIMITS = {
    AttemptKind.CODE_REQUEST: Limit(timedelta(hours=1), per_subject=5, per_address=60),
    AttemptKind.PASSWORD: Limit(timedelta(minutes=15), per_subject=10, per_address=100),
    AttemptKind.SECOND_FACTOR: Limit(timedelta(minutes=15), per_subject=5, per_address=100),
}
