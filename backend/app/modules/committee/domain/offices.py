import enum


class Office(enum.StrEnum):
    """The values are the roles in `access` that an office brings."""

    CHAIRMAN = "chairman"
    SECRETARY = "secretary"
    TREASURER = "treasurer"
    COMMITTEE_MEMBER = "committee_member"


# One person holds each of these at a time. They also agree to new holders.
SINGLE_SEATS = frozenset({Office.CHAIRMAN, Office.SECRETARY, Office.TREASURER})


class HoldingKind(enum.StrEnum):
    ELECTED = "elected"
    CO_OPTED = "co_opted"
    # Fills a vacant office until a stated day.
    ACTING = "acting"


class TermBasis(enum.StrEnum):
    """How this committee came into office."""

    FIRST_COMMITTEE = "first_committee"
    ELECTION = "election"
    AUTHORITY_ORDER = "authority_order"


def approvers_of(office: Office) -> frozenset[Office]:
    """The chairman agrees to everybody else. Any of the three agrees to a new chairman, so that a
    vacant chair can be filled."""
    return SINGLE_SEATS if office is Office.CHAIRMAN else frozenset({Office.CHAIRMAN})
