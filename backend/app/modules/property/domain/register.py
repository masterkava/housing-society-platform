import enum
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction


class LegalBasis(enum.StrEnum):
    """How the owners came to own the flat."""

    FIRST_SALE = "first_sale"
    RESALE = "resale"
    GIFT = "gift"
    INHERITANCE = "inheritance"
    NOMINATION = "nomination"
    COURT_ORDER = "court_order"
    OTHER = "other"
    UNKNOWN = "unknown"


class OccupancyKind(enum.StrEnum):
    OWNER = "owner"
    LET = "let"
    COMPANY = "company"
    CARETAKER = "caretaker"


class Relationship(enum.StrEnum):
    """To the person whose household it is. Children are only counted, never named."""

    PRIMARY = "primary"
    CO_OWNER = "co_owner"
    CO_TENANT = "co_tenant"
    SPOUSE = "spouse"
    PARENT = "parent"
    ADULT_CHILD = "adult_child"
    SIBLING = "sibling"
    RELATIVE = "relative"
    EMPLOYEE = "employee"
    OTHER = "other"


class PoliceCheck(enum.StrEnum):
    NOT_STARTED = "not_started"
    SUBMITTED = "submitted"
    VERIFIED = "verified"


class VehicleKind(enum.StrEnum):
    CAR = "car"
    TWO_WHEELER = "two_wheeler"
    BICYCLE = "bicycle"
    OTHER = "other"


class SlotKind(enum.StrEnum):
    COVERED = "covered"
    OPEN = "open"
    STILT = "stilt"
    BASEMENT = "basement"


class CertificateEnd(enum.StrEnum):
    TRANSFERRED = "transferred"
    REPLACED = "replaced"
    ENTERED_WRONGLY = "entered_wrongly"


class RegisterPart(enum.StrEnum):
    """What the society confirms as correct, one part at a time."""

    OWNERS = "owners"
    RESIDENTS = "residents"
    MEMBERS = "members"
    PARKING = "parking"


class UnitPower(enum.StrEnum):
    """What an owner can allow a tenant, and the head of a household the others in it."""

    MANAGE_HOUSEHOLD = "manage_household"
    MANAGE_VEHICLES = "manage_vehicles"


@dataclass(frozen=True)
class Share:
    party_id: uuid.UUID
    numerator: int | None = None
    denominator: int | None = None


class SharesWrong(ValueError):
    pass


def check_shares(shares: Sequence[Share]) -> bool:
    """Whether the deed states shares. If it does, they make exactly one whole."""
    stated = [
        Fraction(share.numerator, share.denominator)
        for share in shares
        if share.numerator and share.denominator
    ]
    if not stated:
        return False
    if len(stated) < len(shares):
        raise SharesWrong("State a share for every owner, or for none")
    if sum(stated) != 1:
        raise SharesWrong("The shares do not make one whole")
    return True
