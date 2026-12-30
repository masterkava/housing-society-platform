"""Messages in the app that are old enough to delete."""

from datetime import datetime

from sqlalchemy import ColumnElement, select

from app.core.database import SocietyUnitOfWork
from app.core.retention import OldRecords, count_rows, delete_rows
from app.modules.notifications.infrastructure.tables import Delivery, Message

# Its deliveries prove whom a notice reached, for example the one for a general meeting.
PROOF = "announcements.notice"


def _old(before: datetime) -> tuple[ColumnElement[bool], ...]:
    return Message.source_type != PROOF, Message.created_at < before


def _delete(uow: SocietyUnitOfWork, before: datetime, limit: int) -> int:
    ids = uow.session.scalars(
        select(Message.id).where(Message.society_id == uow.society_id, *_old(before)).limit(limit)
    ).all()
    delete_rows(uow, Delivery, None, Delivery.message_id.in_(ids))
    return delete_rows(uow, Message, None, Message.id.in_(ids))


OLD_MESSAGES = OldRecords(
    "messages", lambda uow, before: count_rows(uow, Message, *_old(before)), _delete
)
