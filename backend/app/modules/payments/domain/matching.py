"""Which movement at the bank is which movement in the books."""

import re
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

# A number that is long enough to be found inside other text without meaning something else.
LONG = 8
# Cheque numbers have six digits, and banks leave out the zeros in front.
SHORT = 3
# How many days the bank may be before the books, or after them.
_BY_REFERENCE = (-60, 120)
_BY_AMOUNT = (-31, 100)
_CLOSE = 3
_SHOWN = 3


def reference_key(reference: str) -> str:
    return re.sub(r"[^0-9A-Z]", "", reference.upper())


@dataclass(frozen=True)
class BankLine:
    id: uuid.UUID
    on: date
    # Below zero is money that went out.
    amount: Decimal
    description: str
    reference: str | None = None


@dataclass(frozen=True)
class BookItem:
    id: uuid.UUID
    on: date
    amount: Decimal
    reference: str | None = None
    # Who paid, and for which flat.
    names: Sequence[str] = ()


@dataclass(frozen=True)
class Candidate:
    item: BookItem
    same_reference: bool
    same_name: bool
    days: int
    # Only these two have this number, or nothing else fits either of them as well.
    clear: bool = False


def _tokens(text: str) -> set[str]:
    return {_plain(one) for one in re.findall(r"[0-9A-Z]+", text.upper())}


def _plain(token: str) -> str:
    return token.lstrip("0") if token.isdigit() else token


def mentions(line: BankLine, reference: str | None) -> bool:
    """Whether the bank names this cheque or transfer."""
    if not reference:
        return False
    key = _plain(reference_key(reference))
    if len(key) < SHORT or not re.search(r"\d", key):
        return False
    own = line.reference or ""
    if key == _plain(reference_key(own)) or key in _tokens(f"{own} {line.description}"):
        return True
    text = reference_key(f"{own} {line.description}")
    # People write "UTR 4123..." where the bank writes "UPI/4123...".
    parts = [key, *_tokens(reference)]
    return any(len(one) >= LONG and re.search(r"\d", one) and one in text for one in parts)


def names_match(line: BankLine, names: Sequence[str]) -> bool:
    words = _tokens(line.description)
    for name in names:
        if re.search(r"\d", name):
            # A flat, such as "A-101".
            key = reference_key(name)
            if len(key) >= SHORT and (key in words or name.upper() in line.description.upper()):
                return True
        elif words & {one for one in _tokens(name) if len(one) >= 4}:
            return True
    return False


def _by_amount[T: (BankLine, BookItem)](rows: Sequence[T]) -> dict[Decimal, list[T]]:
    found: dict[Decimal, list[T]] = defaultdict(list)
    for row in rows:
        found[row.amount].append(row)
    return found


def exact_pairs(
    lines: Sequence[BankLine], items: Sequence[BookItem]
) -> list[tuple[BankLine, BookItem]]:
    """The same amount and the same number, and only one of each. Nothing else is certain."""
    by_amount = _by_amount(items)
    first, last = _BY_REFERENCE
    of_line: dict[uuid.UUID, list[BookItem]] = {}
    of_item: dict[uuid.UUID, int] = defaultdict(int)
    for line in lines:
        fits = [
            item
            for item in by_amount.get(line.amount, ())
            if first <= (line.on - item.on).days <= last and mentions(line, item.reference)
        ]
        of_line[line.id] = fits
        for item in fits:
            of_item[item.id] += 1
    return [
        (line, of_line[line.id][0])
        for line in lines
        if len(of_line[line.id]) == 1 and of_item[of_line[line.id][0].id] == 1
    ]


def candidates(
    lines: Sequence[BankLine], items: Sequence[BookItem]
) -> dict[uuid.UUID, list[Candidate]]:
    """For each line what it may be, the likeliest first. A person decides."""
    by_amount = _by_amount(items)
    first, last = _BY_AMOUNT
    certain = {(line.id, item.id) for line, item in exact_pairs(lines, items)}
    fits: dict[uuid.UUID, list[Candidate]] = {}
    of_item: dict[uuid.UUID, int] = defaultdict(int)
    near_item: dict[uuid.UUID, int] = defaultdict(int)
    for line in lines:
        found = []
        for item in by_amount.get(line.amount, ()):
            days, same = (line.on - item.on).days, mentions(line, item.reference)
            if same or first <= days <= last:
                found.append(Candidate(item, same, names_match(line, item.names), days))
                of_item[item.id] += 1
                near_item[item.id] += abs(days) <= _CLOSE
        found.sort(key=lambda one: (not one.same_reference, not one.same_name, abs(one.days)))
        fits[line.id] = found

    def is_clear(line_id: uuid.UUID, one: Candidate, others: Sequence[Candidate]) -> bool:
        if (line_id, one.item.id) in certain:
            return True
        near = abs(one.days) <= _CLOSE
        if len(others) == 1 and of_item[one.item.id] == 1:
            return one.same_reference or one.same_name or near
        # What the society pays every month is the same amount again. The day tells which month.
        # Many members pay the same amount within days, so this says nothing about money that came.
        return (
            one.item.amount < 0
            and near
            and near_item[one.item.id] == 1
            and sum(abs(other.days) <= _CLOSE or other.same_reference for other in others) == 1
        )

    return {
        line_id: [
            Candidate(
                one.item,
                one.same_reference,
                one.same_name,
                one.days,
                clear=is_clear(line_id, one, found),
            )
            for one in found[:_SHOWN]
        ]
        for line_id, found in fits.items()
        if found
    }
