"""Tables that leave the program as CSV files."""

import csv
import io
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

Cell = str | int | Decimal | date | None

# A spreadsheet runs a cell that begins like this as a formula, and names come from people.
_FORMULA = ("=", "+", "-", "@", "\t", "\r")


@dataclass(frozen=True)
class Table:
    heads: Sequence[str]
    rows: Sequence[Sequence[Cell]]


def _as_text(cell: Cell) -> str:
    if cell is None:
        return ""
    if isinstance(cell, str):
        return f"'{cell}" if cell.lstrip(" ").startswith(_FORMULA) else cell
    # A day as 2026-04-01, which no computer reads as another day.
    return str(cell)


def to_csv(table: Table) -> bytes:
    """With the mark that tells Excel to expect letters of every language."""
    text = io.StringIO(newline="")
    writer = csv.writer(text)
    rows: Iterable[Sequence[Cell]] = (table.heads, *table.rows)
    writer.writerows([_as_text(cell) for cell in row] for row in rows)
    return text.getvalue().encode("utf-8-sig")
