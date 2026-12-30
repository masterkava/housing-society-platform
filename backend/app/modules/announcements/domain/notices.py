"""What a notice is, and whom it is meant for."""

import enum
import uuid
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field


class NoticeKind(enum.StrEnum):
    GENERAL = "general"
    # Water, power, the lift.
    SERVICE = "service"
    MEETING = "meeting"
    EVENT = "event"
    # Goes out at once, to every phone and at any hour.
    EMERGENCY = "emergency"


class NoticeStatus(enum.StrEnum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    SCHEDULED = "scheduled"
    SENT = "sent"
    # Nobody got it. It can be published again.
    FAILED = "failed"
    WITHDRAWN = "withdrawn"
    DISCARDED = "discarded"


# Whose texts and choices apply, see `notifications.domain.templates`.
TEMPLATE_OF: Mapping[NoticeKind, str] = {
    NoticeKind.GENERAL: "announcements.notice",
    NoticeKind.SERVICE: "announcements.service_notice",
    NoticeKind.MEETING: "announcements.notice",
    NoticeKind.EVENT: "announcements.notice",
    NoticeKind.EMERGENCY: "announcements.emergency_notice",
}


class Group(enum.StrEnum):
    EVERYONE = "everyone"
    OWNERS = "owners"
    # Whoever lives there, owner or not.
    RESIDENTS = "residents"
    TENANTS = "tenants"
    COMMITTEE = "committee"
    STAFF = "staff"


# These belong to a flat, so they can be limited to some buildings or flats.
OF_A_FLAT = frozenset({Group.OWNERS, Group.RESIDENTS, Group.TENANTS})


@dataclass(frozen=True)
class Audience:
    """The union of its groups. Without a place, the whole society is meant."""

    groups: frozenset[Group]
    node_ids: frozenset[uuid.UUID] = frozenset()
    unit_ids: frozenset[uuid.UUID] = frozenset()

    @property
    def limited(self) -> bool:
        return bool(self.node_ids or self.unit_ids)

    def problem(self) -> str | None:
        if not self.groups:
            return "choose_group"
        if self.limited and not self.groups <= OF_A_FLAT:
            return "group_has_no_place"
        return None


@dataclass
class Standing:
    """What somebody is in the society today."""

    owns: set[uuid.UUID] = field(default_factory=set)
    lives_in: set[uuid.UUID] = field(default_factory=set)
    rents: set[uuid.UUID] = field(default_factory=set)
    in_committee: bool = False
    on_staff: bool = False


def meant_flats(
    standing: Standing, audience: Audience, units: Collection[uuid.UUID] | None
) -> set[uuid.UUID] | None:
    """None if the notice is not for them, or else the flats for which it is.

    `units` are the flats of the places in the audience, or None for the whole society.
    """
    groups = audience.groups
    flats: set[uuid.UUID] = set()
    if groups & {Group.OWNERS, Group.EVERYONE}:
        flats |= standing.owns
    if groups & {Group.RESIDENTS, Group.EVERYONE}:
        flats |= standing.lives_in
    if Group.TENANTS in groups:
        flats |= standing.rents
    if units is not None:
        flats &= set(units)
    meant = (
        bool(flats)
        or Group.EVERYONE in groups
        or (Group.COMMITTEE in groups and standing.in_committee)
        or (Group.STAFF in groups and standing.on_staff)
    )
    return flats if meant else None
