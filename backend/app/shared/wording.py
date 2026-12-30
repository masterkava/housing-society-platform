"""Amounts and dates as people in India read them, for messages in English and papers in the
languages of the app."""

import enum
from collections.abc import Mapping
from datetime import date
from decimal import Decimal


class Language(enum.StrEnum):
    ENGLISH = "en"
    MARATHI = "mr"
    HINDI = "hi"


# By the English text: the same in Marathi and in Hindi. No native speaker has checked them yet.
type Catalogue = Mapping[str, tuple[str, str]]


def translate(catalogue: Catalogue, language: Language, text: str, **values: str) -> str:
    """A text that is missing in the catalogue is a mistake of ours, and a test finds it."""
    if language is not Language.ENGLISH:
        text = catalogue[text][0 if language is Language.MARATHI else 1]
    return text.format(**values) if values else text


_MONTHS = (
    "January", "February", "March", "April", "May", "June", "July", "August", "September",
    "October", "November", "December",
)  # fmt: skip
_OTHER_MONTHS = {
    Language.MARATHI: (
        "जानेवारी", "फेब्रुवारी", "मार्च", "एप्रिल", "मे", "जून", "जुलै", "ऑगस्ट", "सप्टेंबर",
        "ऑक्टोबर", "नोव्हेंबर", "डिसेंबर",
    ),
    Language.HINDI: (
        "जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर",
        "अक्टूबर", "नवंबर", "दिसंबर",
    ),
}  # fmt: skip
_TO: Catalogue = {"{start} to {end}": ("{start} ते {end}", "{start} से {end}")}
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


def day_name(day: date, language: Language = Language.ENGLISH) -> str:
    """5 Dec 2026. Marathi and Hindi write the whole month, because cut letters mislead."""
    months = _OTHER_MONTHS.get(language)
    month = months[day.month - 1] if months else _MONTHS[day.month - 1][:3]
    return f"{day.day} {month} {day.year}"


def from_to(start: str, end: str, language: Language = Language.ENGLISH) -> str:
    return translate(_TO, language, "{start} to {end}", start=start, end=end)


def span_name(first: date, last: date, language: Language = Language.ENGLISH) -> str:
    """The months of a bill: "October 2026", or "October to December 2026"."""
    months = _OTHER_MONTHS.get(language, _MONTHS)
    start, end = months[first.month - 1], months[last.month - 1]
    if (first.year, first.month) == (last.year, last.month):
        return f"{start} {first.year}"
    if first.year == last.year:
        return f"{from_to(start, end, language)} {last.year}"
    return from_to(f"{start} {first.year}", f"{end} {last.year}", language)


def in_words(amount: Decimal) -> str:
    """As it is written on a receipt, so that a figure cannot be changed unnoticed. In English in
    every language, until somebody who grew up with them has checked the number words of the others:
    a wrong one on a receipt is worse than an English one."""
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
