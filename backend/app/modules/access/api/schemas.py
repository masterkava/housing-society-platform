import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, StringConstraints

from app.core.http import ApiModel
from app.modules.access.domain.catalogue import RoleKey
from app.modules.identity.public import ContactKind

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class ReasonInput(ApiModel):
    reason: Reason


class MySocietyView(ApiModel):
    society_id: uuid.UUID
    name: str
    status: Literal["onboarding", "active", "suspended", "closed"]


class MySocieties(ApiModel):
    items: list[MySocietyView]


class OfferedInvitationView(ApiModel):
    id: uuid.UUID
    society_id: uuid.UUID
    society_name: str
    expires_at: datetime


class OfferedInvitations(ApiModel):
    items: list[OfferedInvitationView]


class AcceptedInvitation(ApiModel):
    society_id: uuid.UUID


class CapabilitiesView(ApiModel):
    society_status: Literal["onboarding", "active", "suspended", "closed"]
    permissions: list[str]


class InvitationInput(ApiModel):
    display_name: Name = Field(repr=False)
    contact_kind: ContactKind
    contact: str = Field(max_length=254, repr=False)


class InvitationView(ApiModel):
    id: uuid.UUID
    display_name: str = Field(repr=False)
    contact_kind: ContactKind
    contact_hint: str = Field(description="The end of the number, or a shortened address")
    created_at: datetime
    expires_at: datetime


class InvitationPage(ApiModel):
    items: list[InvitationView]
    next_cursor: str | None


class MembershipView(ApiModel):
    id: uuid.UUID
    display_name: str = Field(repr=False)
    started_at: datetime


class MembershipPage(ApiModel):
    items: list[MembershipView]
    next_cursor: str | None


class RoleView(ApiModel):
    role: RoleKey
    permissions: list[str]
    proposed_by: list[RoleKey]
    approved_by: list[RoleKey] = Field(description="Empty when no second person is needed")


class RoleList(ApiModel):
    items: list[RoleView]


class AssignmentInput(ApiModel):
    membership_id: uuid.UUID
    role: RoleKey
    reason: Reason
    valid_until: AwareDatetime | None = None


class AssignmentView(ApiModel):
    id: uuid.UUID
    membership_id: uuid.UUID
    role: RoleKey
    status: Literal["proposed", "active", "rejected", "ended"]
    reason: str
    proposed_at: datetime
    decided_at: datetime | None
    valid_until: datetime | None
    ended_at: datetime | None


class ListedAssignment(AssignmentView):
    display_name: str = Field(repr=False)


class AssignmentPage(ApiModel):
    items: list[ListedAssignment]
    next_cursor: str | None
