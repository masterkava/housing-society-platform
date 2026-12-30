import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import Field, StringConstraints

from app.core.fields import Day, Money, Name, Reason, Version
from app.core.http import ApiModel
from app.modules.assets.domain.contracts import ContractKind, ContractState

Covers = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class ContractInput(ApiModel):
    kind: ContractKind
    covers: Covers
    vendor_id: uuid.UUID | None = Field(
        default=None, description="A vendor of the society. Otherwise `company` is given"
    )
    company: Name | None = None
    starts_on: Day
    ends_on: Annotated[Day, Field(description="The last day that is covered")]
    amount: Annotated[Money | None, Field(description="For the whole term")] = None
    note: Note | None = None
    file_id: uuid.UUID | None = Field(
        default=None, description="An uploaded file that is ready, with the signed contract"
    )


class ContractUpdate(ContractInput):
    version: Version


class ContractClose(ApiModel):
    reason: Reason


class ContractView(ApiModel):
    id: uuid.UUID
    version: int
    kind: ContractKind
    covers: str
    vendor_id: uuid.UUID | None
    # The vendor's name, or what was typed.
    company_name: str
    starts_on: date
    ends_on: date
    amount: Money | None
    note: str | None
    state: ContractState
    # The day on which people are reminded, unless it is renewed or closed by then.
    remind_on: date
    file_id: uuid.UUID | None
    file_name: str | None
    renews_id: uuid.UUID | None
    renewed_by: uuid.UUID | None
    closed_at: datetime | None
    close_reason: str | None


class ContractList(ApiModel):
    items: list[ContractView]
    next_cursor: str | None


class ContractVendor(ApiModel):
    id: uuid.UUID
    name: str


class ContractVendors(ApiModel):
    items: list[ContractVendor]


class ContractLink(ApiModel):
    url: str
    expires_at: datetime
