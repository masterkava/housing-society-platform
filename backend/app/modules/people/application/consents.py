"""What people were told about their data, and what they agreed to. Every decision is a new row."""

import uuid
from collections.abc import Collection
from datetime import datetime

from sqlalchemy import func, select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import PermissionDenied
from app.core.paging import id_from_cursor
from app.modules.people.domain.people import ConsentDecision, ConsentPurpose
from app.modules.people.infrastructure.tables import ConsentRecord
from app.shared.identifiers import new_id
from app.shared.pagination import Page, encode_cursor

# The words beside the switch that shares a number. Raise it when their meaning changes.
SHARING_WORDING = 1


def record_consent(
    uow: SocietyUnitOfWork,
    clock: Clock,
    purpose: ConsentPurpose,
    decision: ConsentDecision,
    wording_version: int,
    contact_point_id: uuid.UUID | None = None,
) -> None:
    """Always for the person who acts. Nobody agrees for somebody else."""
    person = uow.context.actor.user_id
    if person is None:
        raise PermissionDenied
    uow.session.add(
        ConsentRecord(
            id=new_id(),
            society_id=uow.society_id,
            user_account_id=person,
            purpose=purpose,
            decision=decision,
            wording_version=wording_version,
            contact_point_id=contact_point_id,
            at=clock.now(),
        )
    )
    uow.session.flush()


def notice_seen_at(uow: SocietyUnitOfWork, wording_version: int) -> datetime | None:
    """When the acting person confirmed this version of the notice."""
    return uow.session.scalar(
        select(func.min(ConsentRecord.at)).where(
            ConsentRecord.society_id == uow.society_id,
            ConsentRecord.user_account_id == uow.context.actor.user_id,
            ConsentRecord.purpose == ConsentPurpose.PRIVACY_NOTICE,
            ConsentRecord.wording_version == wording_version,
        )
    )


def count_informed(
    uow: SocietyUnitOfWork, accounts: Collection[uuid.UUID], wording_version: int
) -> int:
    """How many of these people have confirmed this version of the notice."""
    query = select(func.count(ConsentRecord.user_account_id.distinct())).where(
        ConsentRecord.society_id == uow.society_id,
        ConsentRecord.user_account_id.in_(accounts),
        ConsentRecord.purpose == ConsentPurpose.PRIVACY_NOTICE,
        ConsentRecord.wording_version == wording_version,
    )
    return uow.session.scalar(query) or 0


def list_consents(
    uow: SocietyUnitOfWork, *, limit: int, cursor: str | None = None
) -> Page[ConsentRecord]:
    """The latest first. The caller has checked its own permission."""
    query = select(ConsentRecord).where(ConsentRecord.society_id == uow.society_id)
    if cursor is not None:
        query = query.where(ConsentRecord.id < id_from_cursor(cursor))
    rows = uow.session.scalars(query.order_by(ConsentRecord.id.desc()).limit(limit + 1)).all()
    page = rows[:limit]
    return Page(page, encode_cursor(page[-1].id) if len(rows) > limit else None)
