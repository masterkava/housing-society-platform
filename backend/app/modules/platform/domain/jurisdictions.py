"""Defaults and limits of state law, by state and kind of society (ADR-019).

Each version is fixed once a society has adopted it. A change of law is a new version.

NOT LEGAL ADVICE. The Maharashtra entry follows a 2019 bill and commentary, see
RISKS_AND_ASSUMPTIONS.md section 4. A society lawyer must confirm it before real use.
"""

import enum
from dataclasses import dataclass
from decimal import Decimal

from app.modules.platform.domain.societies import OrganisationType


class MemberClass(enum.StrEnum):
    MEMBER = "member"
    JOINT = "joint"
    ASSOCIATE = "associate"
    PROVISIONAL = "provisional"


@dataclass(frozen=True)
class JurisdictionProfile:
    key: str
    version: int
    member_classes: tuple[MemberClass, ...]
    issues_share_certificates: bool
    # The holder named first votes for all joint holders.
    first_holder_votes: bool
    # A buyer becomes a member only when the dues of the flat are paid.
    transfer_needs_clear_dues: bool
    # What members may be charged. None: the state sets no limit that we know of.
    interest_cap_percent: Decimal | None = None
    service_charges_equal: bool = False
    non_occupancy_cap_percent: Decimal | None = None
    # Least contributions, in percent of the construction cost for each year.
    sinking_fund_least_percent: Decimal | None = None
    repair_fund_least_percent: Decimal | None = None
    # Clear days between the notice of a general meeting and the meeting. None: no rule known.
    annual_meeting_notice_days: int | None = None
    special_meeting_notice_days: int | None = None
    redevelopment_meeting_notice_days: int | None = None
    confirmed_by_lawyer: bool = False


GENERAL = JurisdictionProfile(
    key="general",
    version=1,
    member_classes=(MemberClass.MEMBER, MemberClass.JOINT, MemberClass.ASSOCIATE),
    issues_share_certificates=False,
    first_holder_votes=False,
    transfer_needs_clear_dues=False,
)
MAHARASHTRA_COOPERATIVE = JurisdictionProfile(
    key="maharashtra_cooperative",
    version=1,
    member_classes=tuple(MemberClass),
    issues_share_certificates=True,
    first_holder_votes=True,
    transfer_needs_clear_dues=True,
    interest_cap_percent=Decimal(12),
    service_charges_equal=True,
    non_occupancy_cap_percent=Decimal(10),
    sinking_fund_least_percent=Decimal("0.25"),
    repair_fund_least_percent=Decimal("0.75"),
    # Model bye-law 99, and rule 106C-13(3) of the amended state rules of 2026.
    annual_meeting_notice_days=14,
    special_meeting_notice_days=5,
    redevelopment_meeting_notice_days=14,
)

# Oldest version first. A version is never removed.
PROFILES = (GENERAL, MAHARASHTRA_COOPERATIVE)
_LATEST = {
    ("MH", OrganisationType.COOPERATIVE_HOUSING_SOCIETY): MAHARASHTRA_COOPERATIVE,
}


def latest_profile(state_code: str, organisation_type: OrganisationType) -> JurisdictionProfile:
    return _LATEST.get((state_code, organisation_type), GENERAL)


def find_profile(key: str, version: int) -> JurisdictionProfile:
    return next(p for p in PROFILES if (p.key, p.version) == (key, version))
