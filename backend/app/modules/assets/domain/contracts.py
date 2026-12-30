"""Maintenance contracts of the society: what they cover, and where each one stands."""

import enum
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from app.shared.dates import INDIA


class ContractKind(enum.StrEnum):
    LIFT = "lift"
    WATER_TANK = "water_tank"
    PEST_CONTROL = "pest_control"
    FIRE_SAFETY = "fire_safety"
    GENERATOR = "generator"
    PUMPS = "pumps"
    CCTV = "cctv"
    OTHER = "other"


class ContractState(enum.StrEnum):
    """Follows from the dates, so it is never stored."""

    UPCOMING = "upcoming"
    RUNNING = "running"
    # Within the time of the reminder, and nothing follows it yet.
    ENDING = "ending"
    # Over, and nothing follows it.
    LAPSED = "lapsed"
    RENEWED = "renewed"
    CLOSED = "closed"


REMIND_BEFORE = timedelta(days=30)
_MORNING = time(9)


@dataclass(frozen=True)
class Term:
    """Both days are covered."""

    starts_on: date
    ends_on: date

    @property
    def remind_on(self) -> date:
        return self.ends_on - REMIND_BEFORE

    @property
    def remind_at(self) -> datetime:
        return datetime.combine(self.remind_on, _MORNING, INDIA)


def state_on(day: date, term: Term, *, closed: bool, renewed: bool) -> ContractState:
    if closed:
        return ContractState.CLOSED
    if renewed and day > term.ends_on:
        return ContractState.RENEWED
    if day < term.starts_on:
        return ContractState.UPCOMING
    if renewed or day < term.remind_on:
        return ContractState.RUNNING
    return ContractState.ENDING if day <= term.ends_on else ContractState.LAPSED
