import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import BeforeValidator, Field, StringConstraints

from app.core.fields import Day, Name, Reason, ShortText, Version
from app.core.http import ApiModel
from app.modules.identity.public import ContactKind
from app.modules.people.domain.people import Basis, DocumentKind, PartyKind, Power, Visibility


class ContactInput(ApiModel):
    kind: ContactKind
    value: str = Field(max_length=254, repr=False)


class PartyInput(ApiModel):
    kind: PartyKind = PartyKind.PERSON
    display_name: Name
    contacts: Annotated[list[ContactInput], Field(max_length=6)] = Field(default=[])


class PartyChange(ApiModel):
    version: Version
    kind: PartyKind
    display_name: Name


class PartySummary(ApiModel):
    id: uuid.UUID
    kind: PartyKind
    display_name: str


class PartyPage(ApiModel):
    items: list[PartySummary]
    next_cursor: str | None


class ContactView(ApiModel):
    id: uuid.UUID
    kind: ContactKind
    hint: str = Field(description="The end of the number, or a shortened address")
    value: str | None = Field(
        repr=False, description="Only when the person shares it, or when it is your own"
    )
    visibility: Visibility


class DocumentView(ApiModel):
    kind: DocumentKind
    last_four: str
    verified_at: datetime


class PartyView(PartySummary):
    version: int
    merged_into: uuid.UUID | None
    signs_in: bool = Field(description="Whether this person has access to the society's app")
    contacts: list[ContactView]
    documents: list[DocumentView] = Field(description="Empty for those who may not see them")


class MergeInput(ApiModel):
    into: uuid.UUID
    reason: Reason


class RevealedContact(ApiModel):
    value: str = Field(repr=False)


class DocumentInput(ApiModel):
    kind: DocumentKind
    last_four: Annotated[
        str,
        BeforeValidator(lambda value: value.upper() if isinstance(value, str) else value),
        StringConstraints(pattern=r"^[0-9A-Z]{4}$"),
    ]


class RepresentationInput(ApiModel):
    representative_id: uuid.UUID
    represented_id: uuid.UUID
    basis: Basis
    powers: Annotated[list[Power], Field(min_length=1, max_length=10)]
    document: ShortText = Field(description="Which resolution, deed or order gives this right")
    valid_from: Day
    valid_until: Day | None = None


class RepresentationView(ApiModel):
    id: uuid.UUID
    representative: PartySummary
    represented: PartySummary
    basis: Basis
    powers: list[Power]
    document: str
    valid_from: date
    valid_until: date | None
    status: str
    proposed_at: datetime


class RepresentationPage(ApiModel):
    items: list[RepresentationView]
    next_cursor: str | None


class ReasonInput(ApiModel):
    reason: Reason


class OwnRecordView(ApiModel):
    party: PartySummary | None = Field(
        description="Empty when the society has no entry for you in its register"
    )
    contacts: list[ContactView]


class ShareInput(ApiModel):
    visibility: Visibility
