import re

_DIGITS = re.compile(r"\d+")


def sort_key(label: str) -> str:
    """Sorts A-2 before A-10, whatever the case."""
    return _DIGITS.sub(lambda digits: digits[0].zfill(8), " ".join(label.lower().split()))
