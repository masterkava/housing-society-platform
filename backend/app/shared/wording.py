"""Amounts and dates as people in India read them, for messages and papers in English."""

from datetime import date
from decimal import Decimal

_MONTHS = (
    "January", "February", "March", "April", "May", "June", "July", "August", "September",
    "October", "November", "December",
)  # fmt: skip
_SMALL = (
    "Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten",
    "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen",
    "Nineteen",
)  # fmt: skip
_TENS = ("", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety")
_STEPS = ((10_000_000, "Crore"), (100_000, "Lakh"), (1000, "Thousand"), (100, "Hundred"))


def figure(amount: Decimal) -> str:
    """12,34,567.50, for a column of figures."""
    whole, paise = f"{abs(amount):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    while head:
        head, tail = head[:-2], f"{head[-2:]},{tail}"
    return f"{'-' if amount < 0 else ''}{tail}.{paise}"


def rupees(amount: Decimal) -> str:
    """₹12,34,567.50, and without the paise if there are none."""
    text = figure(amount).removesuffix(".00")
    return f"-₹{text[1:]}" if text.startswith("-") else f"₹{text}"


def day_name(day: date) -> str:
    """5 Dec 2026"""
    return f"{day.day} {_MONTHS[day.month - 1][:3]} {day.year}"


def span_name(first: date, last: date) -> str:
    """The months of a bill: "October 2026", or "October to December 2026"."""
    start, end = _MONTHS[first.month - 1], _MONTHS[last.month - 1]
    if (first.year, first.month) == (last.year, last.month):
        return f"{start} {first.year}"
    if first.year == last.year:
        return f"{start} to {end} {last.year}"
    return f"{start} {first.year} to {end} {last.year}"


def in_words(amount: Decimal) -> str:
    """As it is written on a receipt, so that a figure cannot be changed unnoticed."""
    paise = int(amount * 100)
    whole, rest = divmod(paise, 100)
    text = f"Rupees {_words(whole)}"
    return f"{text} and {_words(rest)} Paise Only" if rest else f"{text} Only"


def _words(number: int) -> str:
    parts = []
    for size, name in _STEPS:
        if number >= size:
            count, number = divmod(number, size)
            parts.append(f"{_words(count)} {name}")
    if number >= 20:
        tens, number = divmod(number, 10)
        parts.append(f"{_TENS[tens]}-{_SMALL[number]}" if number else _TENS[tens])
    elif number or not parts:
        parts.append(_SMALL[number])
    return " ".join(parts)
