import re

_PAN = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
_GSTIN = re.compile(r"^[0-9]{2}([A-Z]{5}[0-9]{4}[A-Z])[1-9A-Z]Z[0-9A-Z]$")
_IFSC = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")


def tidy(text: str) -> str:
    return re.sub(r"\s", "", text).upper()


def is_pan(text: str) -> bool:
    return bool(_PAN.match(text))


def pan_of_gstin(gstin: str) -> str | None:
    """A GST number contains the holder's account number. None: it is not a GST number."""
    found = _GSTIN.match(gstin)
    return found[1] if found else None


def is_ifsc(text: str) -> bool:
    return bool(_IFSC.match(text))


def number_key(number: str) -> str:
    """The number of a bill without what people write differently."""
    return re.sub(r"[^0-9A-Z]", "", number.upper())
