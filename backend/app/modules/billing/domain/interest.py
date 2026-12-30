"""Interest on overdue amounts: simple, by day, and never on interest (section 7.3)."""

import itertools
import uuid
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction

from app.modules.billing.domain.money import NOTHING, share_out, to_paisa


@dataclass(frozen=True)
class Part:
    """A component that bears interest, and what was settled of it on which day."""

    id: uuid.UUID
    amount: Decimal
    settled: Sequence[tuple[date, Decimal]] = ()

    def unpaid_on(self, day: date) -> Decimal:
        """At the end of that day. Whoever pays today owes no interest for today."""
        return self.amount - sum((amount for on, amount in self.settled if on <= day), NOTHING)


@dataclass(frozen=True)
class Rate:
    """Percent a year, from this day on."""

    since: date
    percent: Decimal


@dataclass(frozen=True)
class Charged:
    """Interest on one component for some days. `end` is the first day that is not covered."""

    component_id: uuid.UUID
    start: date
    end: date
    principal: Decimal
    percent: Decimal
    amount: Decimal


@dataclass(frozen=True)
class Terms:
    rates: Sequence[Rate]
    # More days on which a new line begins, so that days charged before stay as they were.
    cuts: Collection[date] = field(default_factory=tuple)


def first_day(due_on: date, grace_days: int, not_before: date) -> date:
    return max(due_on + timedelta(days=grace_days + 1), not_before)


def days_in_year(day: date) -> int:
    return (date(day.year + 1, 1, 1) - date(day.year, 1, 1)).days


def interest_on(parts: Sequence[Part], start: date, end: date, terms: Terms) -> list[Charged]:
    """For each stretch of days with the same amounts and rate.

    A stretch is rounded once for the whole bill and then shared among its components, so that
    splitting a bill into charges does not change the interest. A day of a leap year counts for
    1/366, which keeps a full year at the yearly rate.
    """
    found: list[Charged] = []
    for first, until in _stretches(parts, start, end, terms):
        percent = _rate_on(terms.rates, first)
        owed = [(part.id, part.unpaid_on(first)) for part in parts]
        owed = [(part_id, amount) for part_id, amount in owed if amount > 0]
        if not percent or not owed:
            continue
        whole = sum((amount for _, amount in owed), NOTHING)
        exact = Fraction(whole) * Fraction(percent) * (until - first).days
        total = to_paisa(exact / 100 / days_in_year(first))
        shares = share_out(total, [Fraction(amount) for _, amount in owed])
        found += [
            Charged(part_id, first, until, amount, percent, share)
            for (part_id, amount), share in zip(owed, shares, strict=True)
        ]
    return found


def _stretches(
    parts: Sequence[Part], start: date, end: date, terms: Terms
) -> Iterator[tuple[date, date]]:
    turns = {start, end, *terms.cuts}
    turns |= {on for part in parts for on, _ in part.settled}
    turns |= {rate.since for rate in terms.rates}
    turns |= {date(year, 1, 1) for year in range(start.year + 1, end.year + 1)}
    days = sorted(day for day in turns if start <= day <= end)
    yield from itertools.pairwise(days)


def _rate_on(rates: Sequence[Rate], day: date) -> Decimal:
    held = [rate for rate in rates if rate.since <= day]
    return max(held, key=lambda rate: rate.since).percent if held else Decimal(0)
