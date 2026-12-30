"""How the amount of a charge came about, in words. `howCharged` in `packages/domain` does the same
for the screens."""

from collections.abc import Mapping
from decimal import Decimal

from app.shared.wording import Catalogue, Language, rupees, translate

# The same words as in the app, `apps/mobile/src/i18n`.
WORDS: Catalogue = {
    "on the meter": ("मीटरवर", "मीटर पर"),
    "parking places": ("पार्किंगच्या जागा", "पार्किंग की जगहें"),
    "covered parking places": ("झाकलेल्या पार्किंगच्या जागा", "ढकी हुई पार्किंग की जगहें"),
    "open parking places": ("खुल्या पार्किंगच्या जागा", "खुली पार्किंग की जगहें"),
    "cars": ("कार", "कार"),
    "two-wheelers": ("दुचाकी", "दोपहिया"),
    "{size} sq ft at {rate}": ("{size} चौ. फूट, दर {rate}", "{size} वर्ग फ़ुट, दर {rate}"),
    "{size} at {rate}": ("{size}, दर {rate}", "{size}, दर {rate}"),
    "One of {of_all} equal parts of {total}": (
        "{total} च्या {of_all} समान भागांपैकी एक",
        "{total} के {of_all} बराबर हिस्सों में से एक",
    ),
    "{weight} of {of_all} parts of {total}": (
        "{total} च्या {of_all} भागांपैकी {weight}",
        "{total} के {of_all} हिस्सों में से {weight}",
    ),
    "{percent}% of {of}": ("{of} चे {percent}%", "{of} का {percent}%"),
    "{what}, times {times}": ("{what}, {times} वेळा", "{what}, {times} बार"),
}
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


def how_charged(inputs: Mapping[str, str | None], language: Language = Language.ENGLISH) -> str:
    """Empty if there is nothing to explain."""

    def say(text: str, **values: str) -> str:
        return translate(WORDS, language, text, **values)

    given = {name: value for name, value in inputs.items() if value}
    times, counted, text = given.get("times", "1"), given.get("counted"), ""
    match given:
        case {"size": size, "rate": rate}:
            by_area = given.get("measure") in _AREAS
            pattern = "{size} sq ft at {rate}" if by_area else "{size} at {rate}"
            text = say(pattern, size=plain(size), rate=_rate(rate))
        case {"total": total, "weight": "1", "of_all": of_all}:
            pattern = "One of {of_all} equal parts of {total}"
            text = say(pattern, of_all=of_all, total=_rate(total))
        case {"total": total, "weight": weight, "of_all": of_all}:
            text = say(
                "{weight} of {of_all} parts of {total}",
                weight=_share(weight),
                of_all=_share(of_all),
                total=_rate(total),
            )
        case {"percent": percent, "of": of}:
            text = say("{percent}% of {of}", percent=plain(percent), of=_rate(of))
        case {"quantity": quantity, "counted": what}:
            text = f"{plain(quantity)} {say(_COUNTED[what]) if what in _COUNTED else ''}".strip()
        case {"amount": amount} if times != "1":
            text = _rate(amount)
    if text and times != "1" and counted != "reading":
        return say("{what}, times {times}", what=text, times=times)
    return text
