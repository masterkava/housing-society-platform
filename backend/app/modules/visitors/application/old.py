"""Visitors, daily help and incidents that are old enough to delete."""

from datetime import datetime

from sqlalchemy import ColumnElement, and_, exists, func, not_, or_

from app.core.database import SocietyUnitOfWork
from app.core.retention import OldRecords, count_rows, delete_rows
from app.modules.visitors.infrastructure.helper_tables import Helper, HelperFlat, HelperStay
from app.modules.visitors.infrastructure.tables import GateEntry, Incident, Pass


def _entries(before: datetime) -> ColumnElement[bool]:
    # Also one that nobody closed. After so long nobody is still inside.
    return GateEntry.updated_at < before


def _passes(before: datetime) -> tuple[ColumnElement[bool], ...]:
    """An entry names its pass, so the entry goes first."""
    return (
        func.greatest(Pass.valid_until, Pass.updated_at) < before,
        ~exists(GateEntry.id).where(
            GateEntry.society_id == Pass.society_id, GateEntry.pass_id == Pass.id
        ),
    )


def _count(uow: SocietyUnitOfWork, before: datetime) -> int:
    """With the passes whose entries would all go first."""
    passes = count_rows(
        uow,
        Pass,
        func.greatest(Pass.valid_until, Pass.updated_at) < before,
        ~exists(GateEntry.id).where(
            GateEntry.society_id == Pass.society_id,
            GateEntry.pass_id == Pass.id,
            GateEntry.updated_at >= before,
        ),
    )
    return count_rows(uow, GateEntry, _entries(before)) + passes


def _delete(uow: SocietyUnitOfWork, before: datetime, limit: int) -> int:
    return delete_rows(uow, GateEntry, limit, _entries(before)) + delete_rows(
        uow, Pass, limit, *_passes(before)
    )


def _incidents(before: datetime) -> tuple[ColumnElement[bool], ...]:
    return Incident.closed_at.is_not(None), Incident.updated_at < before


def _links(before: datetime) -> ColumnElement[bool]:
    return and_(HelperFlat.ended_at.is_not(None), HelperFlat.updated_at < before)


def _stays(before: datetime) -> ColumnElement[bool]:
    over = or_(HelperStay.left_at.is_not(None), HelperStay.exit_missed)
    return and_(over, HelperStay.updated_at < before)


def _helpers(before: datetime) -> tuple[ColumnElement[bool], ...]:
    """Those of whom nothing younger is left. Whom the office took off the list stays on record,
    because otherwise the next guard would let them in again."""
    return (
        Helper.ended_at.is_(None),
        Helper.updated_at < before,
        ~exists(HelperFlat.id).where(
            HelperFlat.society_id == Helper.society_id,
            HelperFlat.helper_id == Helper.id,
            not_(_links(before)),
        ),
        ~exists(HelperStay.id).where(
            HelperStay.society_id == Helper.society_id,
            HelperStay.helper_id == Helper.id,
            not_(_stays(before)),
        ),
    )


def _count_helpers(uow: SocietyUnitOfWork, before: datetime) -> int:
    return (
        count_rows(uow, HelperStay, _stays(before))
        + count_rows(uow, HelperFlat, _links(before))
        + count_rows(uow, Helper, *_helpers(before))
    )


def _delete_helpers(uow: SocietyUnitOfWork, before: datetime, limit: int) -> int:
    stays = delete_rows(uow, HelperStay, limit, _stays(before))
    links = delete_rows(uow, HelperFlat, limit, _links(before))
    if max(stays, links) == limit:
        # More of them wait, and a helper goes last.
        return stays + links
    return stays + links + delete_rows(uow, Helper, limit, *_helpers(before))


OLD_VISITORS = OldRecords("visitors", _count, _delete)
OLD_INCIDENTS = OldRecords(
    "incidents",
    lambda uow, before: count_rows(uow, Incident, *_incidents(before)),
    lambda uow, before, limit: delete_rows(uow, Incident, limit, *_incidents(before)),
)
OLD_HELPERS = OldRecords("helpers", _count_helpers, _delete_helpers)
