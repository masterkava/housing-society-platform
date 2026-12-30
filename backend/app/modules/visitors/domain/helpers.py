"""People who come to work in the flats again and again. No database, no clock."""

import enum
from datetime import date, datetime

from app.shared.dates import INDIA, india_date


class HelperKind(enum.StrEnum):
    MAID = "maid"
    COOK = "cook"
    DRIVER = "driver"
    NANNY = "nanny"
    # Looks after somebody who is ill or old.
    CARER = "carer"
    CAR_CLEANER = "car_cleaner"
    OTHER = "other"


class LinkStatus(enum.StrEnum):
    """Whether a helper works for a household."""

    # The office wrote it down, and the household has not answered yet.
    PROPOSED = "proposed"
    ACTIVE = "active"
    # It never began.
    DECLINED = "declined"
    ENDED = "ended"


OPEN_LINKS = frozenset({LinkStatus.PROPOSED, LinkStatus.ACTIVE})


def exit_was_missed(entered_at: datetime, now: datetime) -> bool:
    """Somebody who comes in again on a later day has left in between, and nobody wrote it down.
    On the same day it is a second tap."""
    return india_date(entered_at) < india_date(now)


def month_of(month: str) -> tuple[date, date]:
    """ "2027-01" as its first day and the first day after it."""
    first = date.fromisoformat(f"{month}-01")
    return first, date(first.year + first.month // 12, first.month % 12 + 1, 1)


def clock_time(instant: datetime) -> str:
    """8:05 am, as messages say it."""
    here = instant.astimezone(INDIA)
    return f"{here.hour % 12 or 12}:{here.minute:02d} {'am' if here.hour < 12 else 'pm'}"
