import enum


class PartyKind(enum.StrEnum):
    PERSON = "person"
    ORGANISATION = "organisation"


class Visibility(enum.StrEnum):
    """Who in the society sees a phone number or address without asking for it. The directory adds
    a wider choice, with its own consent."""

    PRIVATE = "private"
    COMMITTEE = "committee"


class ConsentPurpose(enum.StrEnum):
    """Only what the app really asks. A new optional use of data adds its own purpose."""

    # That somebody read the notice. This is no consent, and nothing depends on it.
    PRIVACY_NOTICE = "privacy_notice"
    CONTACT_SHARING = "contact_sharing"


class ConsentDecision(enum.StrEnum):
    SEEN = "seen"
    GIVEN = "given"
    WITHDRAWN = "withdrawn"


class Basis(enum.StrEnum):
    """Why one party may act for another."""

    COMPANY_SIGNATORY = "company_signatory"
    POWER_OF_ATTORNEY = "power_of_attorney"
    GUARDIAN = "guardian"


class Power(enum.StrEnum):
    """What a representative may do. The property module says what each one allows."""

    MANAGE_HOUSEHOLD = "manage_household"
    MANAGE_VEHICLES = "manage_vehicles"
    GIVE_PERMISSIONS = "give_permissions"
    CONFIRM_TENANTS = "confirm_tenants"


class DocumentKind(enum.StrEnum):
    """Aadhaar is left out on purpose. The society looks at it and stores nothing."""

    PAN = "pan"
    PASSPORT = "passport"
    DRIVING_LICENCE = "driving_licence"
    VOTER_ID = "voter_id"
