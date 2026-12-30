"""How the amount of a charge came about, in words. `howCharged` in `packages/domain` does the same
for the screens."""

from collections.abc import Mapping
from decimal import Decimal

from app.shared.wording import rupees

_AREAS = {"carpet", "built_up", "super_built_up", "private"}
_COUNTED = {
    "reading": "on the meter",
    "parking_slots": "parking places",
    "covered_parking": "covered parking places",
    "open_parking": "open parking places",
    "cars": "cars",
    "two_wheelers": "two-wheelers",
}


def plain(value: str) -> str:
    """ "21.000000" is "21"."""
    return value.rstrip("0").rstrip(".") if "." in value else value


def _rate(value: str) -> str:
    """It can have more than two decimals."""
    short = plain(value)
    return f"₹{short}" if len(short.partition(".")[2]) > 2 else rupees(Decimal(value))


def _share(value: str) -> str:
    parts, _, of = value.partition("/")
    return plain(f"{Decimal(parts) / Decimal(of):.2f}") if of else value


def how_charged(inputs: Mapping[str, str | None]) -> str:
    """Empty if there is nothing to explain."""
    given = {name: value for name, value in inputs.items() if value}
    times, counted, text = given.get("times", "1"), given.get("counted"), ""
    match given:
        case {"size": size, "rate": rate}:
            unit = " sq ft" if given.get("measure") in _AREAS else ""
            text = f"{plain(size)}{unit} at {_rate(rate)}"
        case {"total": total, "weight": "1", "of_all": of_all}:
            text = f"One of {of_all} equal parts of {_rate(total)}"
        case {"total": total, "weight": weight, "of_all": of_all}:
            text = f"{_share(weight)} of {_share(of_all)} parts of {_rate(total)}"
        case {"percent": percent, "of": of}:
            text = f"{plain(percent)}% of {_rate(of)}"
        case {"quantity": quantity, "counted": what}:
            text = f"{plain(quantity)} {_COUNTED.get(what, '')}".strip()
        case {"amount": amount} if times != "1":
            text = _rate(amount)
    return f"{text}, times {times}" if text and times != "1" and counted != "reading" else text
