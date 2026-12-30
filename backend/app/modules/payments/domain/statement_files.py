"""Reads what a bank exports. Every bank names its columns differently and adds lines above and
below the table, so a layout says which column is which, and the balances prove the result."""

import hashlib
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields, replace
from datetime import date
from decimal import Decimal
from itertools import pairwise

ZERO = Decimal("0.00")
# The table starts after some lines about the bank and the account.
_LOOK_FOR_TITLES = 60
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")

type Grid = Sequence[Sequence[str]]


@dataclass(frozen=True)
class Layout:
    """The titles of the columns, as the bank writes them. Money is either in two columns, or in
    one whose sign, or another column with Cr and Dr, says which way it went."""

    day: str
    description: str
    reference: str | None = None
    money_out: str | None = None
    money_in: str | None = None
    amount: str | None = None
    direction: str | None = None
    balance: str | None = None

    @property
    def complete(self) -> bool:
        return bool(self.amount or (self.money_out and self.money_in))

    @property
    def titles(self) -> dict[str, str]:
        return {
            one.name: getattr(self, one.name) for one in fields(self) if getattr(self, one.name)
        }


# What Indian banks call them, without spaces and signs. The likeliest first.
_KNOWN: Mapping[str, Sequence[str]] = {
    "day": (
        "date", "txndate", "trandate", "transactiondate", "postdate", "postingdate", "valuedate",
        "valuedt",
    ),
    "description": (
        "narration", "description", "particulars", "transactionremarks", "transactionparticulars",
        "transactiondetails", "transactiondescription", "details", "remarks",
    ),
    "reference": (
        "chqrefno", "chqrefnumber", "refnochequeno", "chequerefno", "chequenumber", "chequeno",
        "chqno", "instrumentid", "utrnumber", "utr", "referenceno", "refno", "transactionid",
        "tranid",
    ),
    "money_out": (
        "withdrawalamt", "withdrawalamount", "withdrawal", "withdrawals", "debit", "debitamount",
        "withdrawaldr", "debitamt", "dr", "paidout",
    ),
    "money_in": (
        "depositamt", "depositamount", "deposit", "deposits", "credit", "creditamount",
        "depositcr", "creditamt", "cr", "paidin",
    ),
    "amount": ("amount", "transactionamount", "txnamount"),
    "direction": ("drcr", "crdr", "debitcredit", "type", "transactiontype"),
    "balance": (
        "closingbalance", "balance", "runningbalance", "balanceamount", "availablebalance",
    ),
}  # fmt: skip


def _plain(title: str) -> str:
    without_unit = re.sub(r"[^a-z](inr|rs)[^a-z]*$", "", title.lower())
    return re.sub(r"[^a-z0-9]", "", without_unit)


@dataclass(frozen=True)
class FileLine:
    row: int
    on: date
    amount: Decimal
    description: str
    reference: str | None
    balance: Decimal | None


@dataclass(frozen=True)
class FileProblem:
    code: str
    # The row in the file, counted from 1.
    row: int | None = None
    detail: str | None = None


@dataclass(frozen=True)
class FileRead:
    titles: Sequence[str]
    layout: Layout | None
    # The oldest first.
    lines: Sequence[FileLine] = ()
    opening: Decimal | None = None
    closing: Decimal | None = None
    # Rows below the titles that have no date, such as totals and notes.
    skipped: int = 0
    problems: Sequence[FileProblem] = ()


def find_titles(grid: Grid, layout: Layout | None) -> tuple[int, Layout] | None:
    """The row with the titles, and which column is which."""
    for number, row in enumerate(grid[:_LOOK_FOR_TITLES]):
        if layout is not None:
            if set(layout.titles.values()) <= {cell.strip() for cell in row}:
                return number, layout
            continue
        found = _guess(row)
        if found is not None:
            return number, found
    return None


def _guess(row: Sequence[str]) -> Layout | None:
    titles = {_plain(cell): cell.strip() for cell in reversed(row) if cell.strip()}
    named = {
        name: next((titles[one] for one in known if one in titles), None)
        for name, known in _KNOWN.items()
    }
    day, description = named.pop("day"), named.pop("description")
    if day is None or description is None:
        return None
    layout = Layout(day, description, **named)
    if layout.money_out and layout.money_in:
        layout = replace(layout, amount=None, direction=None)
    return layout if layout.complete else None


def read_day(text: str) -> date | None:
    """The day comes first, as everybody in India writes it."""
    text = text.strip()
    if found := re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)", text):
        year, month, day = (int(one) for one in found.groups())
    elif found := re.match(
        r"(\d{1,2})[/.\- ](\d{1,2}|[A-Za-z]{3,9})[/.\-, ]+(\d{4}|\d{2})(?!\d)", text
    ):
        day, year = int(found[1]), int(found[3])
        name = found[2].lower()[:3]
        if not found[2].isdigit() and name not in _MONTHS:
            return None
        month = int(found[2]) if found[2].isdigit() else _MONTHS.index(name) + 1
        year += 2000 if year < 100 else 0
    else:
        return None
    try:
        return date(year, month, day)
    except ValueError:
        return None


def read_money(text: str) -> tuple[Decimal, str | None] | None:
    """The amount, and "cr" or "dr" if it says so. Nothing for an empty cell. Raises ValueError
    for anything that is not an amount."""
    plain = re.sub(r"[\s,₹]|rs\.?|inr", "", text.lower())
    if plain in ("", "-", "--", "nil"):
        return None
    found = re.fullmatch(r"([-+]?)(\(?)(\d*)(?:\.(\d{1,2})0*)?(\)?)\(?(cr|dr)?\.?\)?", plain)
    if not found or not (found[3] or found[4]) or bool(found[2]) != bool(found[5]):
        raise ValueError(text)
    amount = Decimal(f"{found[3] or 0}.{found[4] or '00'}").quantize(ZERO)
    return (-amount if found[1] == "-" or found[2] else amount), found[6]


def _signed(text: str) -> Decimal | None:
    """With Dr below zero, as a bank says it about an account that is overdrawn."""
    found = read_money(text)
    if found is None:
        return None
    amount, side = found
    return -abs(amount) if side == "dr" else amount


def read_file(
    grid: Grid,
    layout: Layout | None = None,
    opening: Decimal | None = None,
    closing: Decimal | None = None,
) -> FileRead:
    """The balances are typed only if the file has none."""
    place = find_titles(grid, layout)
    if place is None:
        widest = max(grid[:_LOOK_FOR_TITLES], key=lambda row: sum(map(bool, row)), default=())
        titles = [cell.strip() for cell in widest if cell.strip()]
        return FileRead(titles, None, problems=[FileProblem("columns_unknown")])
    number, layout = place
    titles = [cell.strip() for cell in grid[number]]
    at = {name: titles.index(title) for name, title in layout.titles.items()}
    lines: list[FileLine] = []
    problems: list[FileProblem] = []
    skipped = 0
    for row, cells in enumerate(grid[number + 1 :], number + 2):
        texts = {
            name: cells[column].strip() if column < len(cells) else ""
            for name, column in at.items()
        }
        if not any(cells):
            continue
        on = read_day(texts["day"])
        if on is None:
            skipped += 1
            continue
        try:
            amount = _amount(texts)
            balance = _signed(texts.get("balance", ""))
        except ValueError as error:
            problems.append(FileProblem("not_an_amount", row, str(error)[:40]))
            continue
        if not amount:
            # "Opening balance" and similar rows, which move nothing. Their balance is proved too.
            skipped += 1
            if balance is None:
                continue
        reference = " ".join(texts.get("reference", "").split())
        lines.append(
            FileLine(
                row,
                on,
                amount,
                " ".join(texts["description"].split())[:500],
                reference[:100] if reference.strip("0- ") else None,
                balance,
            )
        )
    if not any(one.amount for one in lines) and not problems:
        problems.append(FileProblem("no_lines"))
    if problems:
        moved = _moved(lines)
        return FileRead(titles, layout, moved, skipped=skipped, problems=problems)
    return _prove(FileRead(titles, layout, lines, opening, closing, skipped))


def _amount(texts: Mapping[str, str]) -> Decimal:
    if "amount" not in texts:
        out, into = read_money(texts["money_out"]), read_money(texts["money_in"])
        return (into[0] if into else ZERO) - (out[0] if out else ZERO)
    found = read_money(texts["amount"])
    if found is None:
        return ZERO
    amount, side = found
    said = side or re.sub(r"[^a-z]", "", texts.get("direction", "").lower())
    if said[:1] in ("d", "w"):
        return -abs(amount)
    if said[:1] == "c":
        return abs(amount)
    if "direction" in texts:
        raise ValueError(texts["direction"] or texts["amount"])
    return amount


def _prove(read: FileRead) -> FileRead:
    """Opening balance and lines give every later balance, or the file is refused."""
    in_order = list(read.lines)
    if in_order[0].on > in_order[-1].on:
        in_order.reverse()
    if all(one.balance is None for one in in_order):
        if read.opening is None or read.closing is None:
            return replace(read, lines=in_order, problems=[FileProblem("balances_needed")])
        total = sum((one.amount for one in in_order), read.opening)
        problems = (
            [] if total == read.closing else [FileProblem("does_not_add_up", None, str(total))]
        )
        return replace(read, lines=_by_day(in_order), problems=problems)
    # Some banks print the latest first. Within one day only the balances tell.
    attempts = [(one, *_follow(one)) for one in (in_order, in_order[::-1])]
    right = [(lines, opening) for lines, opening, broken in attempts if broken is None]
    if not right:
        problems = [one for one in (attempts[0][2],) if one]
        return replace(read, lines=_moved(in_order), problems=problems)
    lines, opening = next((one for one in right if _sorted(one[0])), right[0])
    closing = sum((one.amount for one in lines), opening)
    return replace(read, lines=_by_day(_moved(lines)), opening=opening, closing=closing)


def _follow(lines: Sequence[FileLine]) -> tuple[Decimal, FileProblem | None]:
    known = next(place for place, one in enumerate(lines) if one.balance is not None)
    opening = (lines[known].balance or ZERO) - sum((one.amount for one in lines[: known + 1]), ZERO)
    running = opening
    for one in lines:
        running += one.amount
        if one.balance is not None and one.balance != running:
            return opening, FileProblem("balance_breaks", one.row, str(running))
    return opening, None


def _sorted(lines: Sequence[FileLine]) -> bool:
    return all(one.on <= after.on for one, after in pairwise(lines))


def _moved(lines: Sequence[FileLine]) -> list[FileLine]:
    return [one for one in lines if one.amount]


def _by_day(lines: Sequence[FileLine]) -> list[FileLine]:
    return sorted(lines, key=lambda one: one.on)


def fingerprints(account: str, lines: Sequence[FileLine]) -> list[str]:
    """The same line in two files gets the same one. Two lines that look alike in one file are two
    payments, so their place among each other counts."""
    seen: Counter[tuple[str, ...]] = Counter()
    found = []
    for one in lines:
        facts = (
            account,
            str(one.on),
            f"{one.amount:.2f}",
            re.sub(r"[^0-9A-Z]", "", f"{one.description}{one.reference or ''}".upper()),
            "" if one.balance is None else f"{one.balance:.2f}",
        )
        seen[facts] += 1
        found.append(hashlib.sha256("|".join((*facts, str(seen[facts]))).encode()).hexdigest())
    return found
