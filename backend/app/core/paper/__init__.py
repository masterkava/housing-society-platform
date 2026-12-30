"""Papers of a society as PDF. A module fills in a `Paper`, and this draws it (ADR-046).

The font holds Latin and Devanagari, so names in Marathi and Hindi are shaped as they should be.
Nothing here reads the network, the clock or the fonts of the machine: the same paper gives the same
file everywhere.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from functools import cache
from pathlib import Path

import typst

_HERE = Path(__file__).parent


@dataclass(frozen=True)
class Letterhead:
    """Who gives the paper."""

    name: str
    lines: Sequence[str] = ()


@dataclass(frozen=True)
class Highlight:
    """The one amount that everybody looks for."""

    name: str
    value: str
    below: str | None = None


@dataclass(frozen=True)
class Sum:
    name: str
    value: str
    strong: bool = False


@dataclass(frozen=True)
class Table:
    columns: Sequence[str]
    rows: Sequence[Sequence[str]]
    # How many of the last columns are figures.
    figures: int = 1
    sums: Sequence[Sum] = ()
    title: str | None = None


@dataclass(frozen=True)
class Note:
    text: str
    title: str | None = None


@dataclass(frozen=True)
class Paper:
    society: Letterhead
    title: str
    number: str
    dated: date
    footer: str
    # Something that takes away its worth, such as a cancellation.
    warning: str | None = None
    facts: Sequence[tuple[str, str]] = ()
    amount: Highlight | None = None
    tables: Sequence[Table] = ()
    notes: Sequence[Note] = ()
    language: str = "en"


@cache
def _fonts() -> typst.Fonts:
    return typst.Fonts(
        include_system_fonts=False,
        include_embedded_fonts=False,
        font_paths=[str(_HERE / "fonts")],
    )


def draw(paper: Paper) -> bytes:
    """Takes some hundredths of a second, so not inside a transaction."""
    return typst.compile(
        str(_HERE / "paper.typ"),
        root=str(_HERE),
        font_paths=_fonts(),
        format="pdf",
        sys_inputs={"paper": json.dumps(asdict(paper), default=str)},
        timestamp=datetime(paper.dated.year, paper.dated.month, paper.dated.day, tzinfo=UTC),
    )


def file_name(title: str, number: str) -> str:
    """ "Bill" and "BL/2026-27/00011" give "Bill-BL-2026-27-00011.pdf"."""
    return re.sub(r"[^A-Za-z0-9]+", "-", f"{title} {number}").strip("-") + ".pdf"
