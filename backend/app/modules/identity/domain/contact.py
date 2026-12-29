"""Phone numbers and email addresses in the one form that is stored and compared."""

import enum
import re
from dataclasses import dataclass, field

_INDIAN_MOBILE = re.compile(r"^(?:\+?91|0)?([6-9]\d{9})$", re.ASCII)
_EMAIL = re.compile(r"^[a-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@(?:[a-z0-9-]{1,63}\.)+[a-z]{2,63}$")
_MAX_EMAIL = 254


class ContactKind(enum.StrEnum):
    PHONE = "phone"
    EMAIL = "email"


class NotAContact(ValueError):
    pass


@dataclass(frozen=True)
class Contact:
    kind: ContactKind
    value: str = field(repr=False)

    @classmethod
    def parse(cls, kind: ContactKind, raw: str) -> Contact:
        if kind is ContactKind.PHONE:
            match = _INDIAN_MOBILE.match(re.sub(r"[\s-]", "", raw))
            if match is None:
                raise NotAContact("Enter a 10-digit Indian mobile number")
            return cls(kind, f"+91{match[1]}")
        email = raw.strip().lower()
        if len(email) > _MAX_EMAIL or _EMAIL.match(email) is None:
            raise NotAContact("Enter a valid email address")
        return cls(kind, email)
