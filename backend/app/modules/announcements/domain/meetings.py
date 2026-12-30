"""How many days a notice of a general meeting has to leave (JurisdictionProfile).

Clear days: neither the day on which the notice goes out nor the day of the meeting counts.
"""

import enum
from dataclasses import dataclass
from datetime import date, timedelta


class MeetingKind(enum.StrEnum):
    ANNUAL = "annual"
    SPECIAL = "special"
    # A special general meeting with rules of its own.
    REDEVELOPMENT = "redevelopment"
    # Of the committee, a festival group and so on. The law says nothing about these.
    OTHER = "other"


def clear_days(sent_on: date, meeting_on: date) -> int:
    return max((meeting_on - sent_on).days - 1, 0)


def last_day_to_send(meeting_on: date, days: int) -> date:
    return meeting_on - timedelta(days=days + 1)


@dataclass(frozen=True)
class MeetingCheck:
    kind: MeetingKind
    on: date
    # None if we know of no rule for this kind of meeting in this state.
    days_needed: int | None
    send_by: date | None
    # The days left if it goes out on the day that was asked about.
    days_given: int
    too_late: bool


def check_meeting(kind: MeetingKind, on: date, sent_on: date, needed: int | None) -> MeetingCheck:
    given = clear_days(sent_on, on)
    return MeetingCheck(
        kind=kind,
        on=on,
        days_needed=needed,
        send_by=None if needed is None else last_day_to_send(on, needed),
        days_given=given,
        too_late=needed is not None and given < needed,
    )
