import uuid
from datetime import datetime
from typing import Annotated

from fastapi import Query

from app.core.database import SocietyUnitOfWork
from app.core.http import ApiModel, in_society, society_router
from app.modules.audit.application.list_audit_records import READ_AUDIT, list_audit_records
from app.shared.pagination import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE

router = society_router("audit")


class AuditChange(ApiModel):
    old: str | None
    new: str | None


class AuditRecordView(ApiModel):
    id: uuid.UUID
    occurred_at: datetime
    actor_kind: str
    actor_user_id: uuid.UUID | None
    action: str
    object_type: str
    object_id: uuid.UUID
    changes: dict[str, AuditChange]
    reason: str | None
    request_id: str


class AuditRecordPage(ApiModel):
    items: list[AuditRecordView]
    next_cursor: str | None


@router.get(
    "/audit-records", operation_id="listAuditRecords", summary="List audit records, newest first"
)
def list_records(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_AUDIT)],
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    cursor: Annotated[str | None, Query(max_length=100)] = None,
    object_type: Annotated[str | None, Query(max_length=100)] = None,
    object_id: uuid.UUID | None = None,
) -> AuditRecordPage:
    page = list_audit_records(
        uow, limit=limit, cursor=cursor, object_type=object_type, object_id=object_id
    )
    return AuditRecordPage(
        items=[AuditRecordView.model_validate(record) for record in page.items],
        next_cursor=page.next_cursor,
    )
