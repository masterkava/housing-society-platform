import uuid

from sqlalchemy import select

from app.core.database import SocietyUnitOfWork
from app.core.errors import FieldError, Invalid
from app.modules.audit.infrastructure.tables import AuditRecord
from app.shared.pagination import InvalidCursor, Page, decode_cursor, encode_cursor

READ_AUDIT = "audit.record.read"


def list_audit_records(
    uow: SocietyUnitOfWork,
    *,
    limit: int,
    cursor: str | None = None,
    object_type: str | None = None,
    object_id: uuid.UUID | None = None,
) -> Page[AuditRecord]:
    """Newest first. Ids are time ordered, so the id is both the sort key and the cursor."""
    uow.authorise(READ_AUDIT)
    query = select(AuditRecord).where(AuditRecord.society_id == uow.society_id)
    if object_type is not None:
        query = query.where(AuditRecord.object_type == object_type)
    if object_id is not None:
        query = query.where(AuditRecord.object_id == object_id)
    if cursor is not None:
        try:
            query = query.where(AuditRecord.id < decode_cursor(cursor))
        except InvalidCursor as error:
            raise Invalid(
                fields=[FieldError("query.cursor", "cursor_invalid", "Unknown cursor")]
            ) from error
    rows = uow.session.scalars(query.order_by(AuditRecord.id.desc()).limit(limit + 1)).all()
    page = rows[:limit]
    return Page(page, encode_cursor(page[-1].id) if len(rows) > limit else None)
