import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from app.core.fields import Day, Reason, Version
from app.core.http import ApiModel
from app.modules.documents.domain.documents import DocumentAudience, DocumentCategory

DocumentTitle = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=2, max_length=150)
]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class FileInput(ApiModel):
    file_name: Annotated[str, StringConstraints(min_length=1, max_length=300)]
    content_type: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    size: Annotated[int, Field(ge=0, le=2**40, description="In bytes")]


class UploadView(ApiModel):
    file_id: uuid.UUID
    url: str = Field(description="Send the bytes here, without the access token")
    method: Literal["PUT"]
    headers: dict[str, str]
    expires_at: datetime


class FileView(ApiModel):
    id: uuid.UUID
    file_name: str
    content_type: str
    size: int
    status: Literal["pending", "ready", "refused"]


class DocumentFields(ApiModel):
    title: DocumentTitle
    category: DocumentCategory
    audience: DocumentAudience
    dated_on: Day | None = None
    note: Note | None = None


class NewDocument(DocumentFields):
    file_id: uuid.UUID
    unit_id: uuid.UUID | None = Field(None, description="For a paper of a flat, and only for that")


class DocumentChange(DocumentFields):
    version: Version


class NewVersion(ApiModel):
    version: Version
    file_id: uuid.UUID
    change: Note | None = None


class DocumentReason(ApiModel):
    reason: Reason


class WhichVersion(ApiModel):
    number: Annotated[int, Field(ge=1)] | None = None


class DocumentSummary(ApiModel):
    id: uuid.UUID
    title: str
    category: DocumentCategory
    audience: DocumentAudience
    dated_on: date | None
    note: str | None
    unit_id: uuid.UUID | None
    unit_label: str | None
    file_name: str
    content_type: str
    size: int
    number: int = Field(description="Of the newest version")
    added_at: datetime = Field(description="When the newest version came")
    restricted: bool = Field(description="It has no link. Ask for the content")
    withdrawn_at: datetime | None


class DocumentList(ApiModel):
    items: list[DocumentSummary]
    next_cursor: str | None


class VersionView(ApiModel):
    number: int
    file_name: str
    content_type: str
    size: int
    change: str | None
    added_at: datetime
    added_by: str | None


class SocietyDocumentView(DocumentSummary):
    version: int
    withdrawn_reason: str | None
    versions: list[VersionView]


class LinkView(ApiModel):
    url: str = Field(description="Opens the file without a sign-in, for some minutes")
    expires_at: datetime
