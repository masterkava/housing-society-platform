import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.paging import id_from_cursor
from app.modules.audit.infrastructure.tables import PlatformAuditRecord
from app.shared.pagination import Page, encode_cursor


def list_platform_audit(
    session: Session, *, limit: int, cursor: str | None = None, object_id: uuid.UUID | None = None
) -> Page[PlatformAuditRecord]:
    """Newest first. The platform module checks the permission before it asks."""
    query = select(PlatformAuditRecord)
    if object_id is not None:
        query = query.where(PlatformAuditRecord.object_id == object_id)
    if cursor is not None:
        query = query.where(PlatformAuditRecord.id < id_from_cursor(cursor))
    rows = session.scalars(query.order_by(PlatformAuditRecord.id.desc()).limit(limit + 1)).all()
    page = rows[:limit]
    return Page(page, encode_cursor(page[-1].id) if len(rows) > limit else None)
