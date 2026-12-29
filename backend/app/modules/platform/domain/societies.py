import enum


class SocietyStatus(enum.StrEnum):
    ONBOARDING = "onboarding"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    CLOSED = "closed"


class OrganisationType(enum.StrEnum):
    COOPERATIVE_HOUSING_SOCIETY = "cooperative_housing_society"
    APARTMENT_ASSOCIATION = "apartment_association"
    GATED_COMMUNITY = "gated_community"
    TOWNSHIP = "township"


# Offboarding and closing come with export and purge, before the second society.
CHANGES: dict[SocietyStatus, frozenset[SocietyStatus]] = {
    SocietyStatus.ACTIVE: frozenset({SocietyStatus.ONBOARDING, SocietyStatus.SUSPENDED}),
    SocietyStatus.SUSPENDED: frozenset({SocietyStatus.ACTIVE}),
}

# ISO 3166-2:IN codes of the states and union territories.
STATES = frozenset(
    [
        "AN",
        "AP",
        "AR",
        "AS",
        "BR",
        "CG",
        "CH",
        "DH",
        "DL",
        "GA",
        "GJ",
        "HP",
        "HR",
        "JH",
        "JK",
        "KA",
        "KL",
        "LA",
        "LD",
        "MH",
        "ML",
        "MN",
        "MP",
        "MZ",
        "NL",
        "OD",
        "PB",
        "PY",
        "RJ",
        "SK",
        "TN",
        "TR",
        "TS",
        "UK",
        "UP",
        "WB",
    ]
)
