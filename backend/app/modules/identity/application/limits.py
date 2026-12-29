"""Rate limits, kept in PostgreSQL so that they hold across processes and restarts."""

import uuid
from datetime import timedelta

from sqlalchemy import ColumnElement, func, select, text, update
from sqlalchemy.orm import Session

from app.core.errors import TooManyRequests
from app.core.logging import get_logger
from app.modules.identity.application.services import IdentityServices, address_group
from app.modules.identity.domain.rules import LIMITS, RESEND_AFTER, AttemptKind
from app.modules.identity.infrastructure.tables import Attempt
from app.shared.identifiers import new_id

log = get_logger(__name__)


def lock(session: Session, name: str) -> None:
    """Makes others with the same name wait until this transaction ends."""
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:name, 0))"), {"name": name}
    )


def reserve_attempt(
    services: IdentityServices,
    kind: AttemptKind,
    *,
    subject: str,
    address: str,
    user_id: uuid.UUID | None = None,
) -> uuid.UUID:
    """Counts the attempt before it is made, so that many at the same moment cannot slip through."""
    limit, now = LIMITS[kind], services.clock.now()
    subject_hash = services.hashes.of(f"attempt:{kind}", subject)
    address_hash = services.hashes.of("attempt:address", address_group(address))
    with services.database.transaction() as session:
        # Always in this order, so that two requests cannot wait for each other.
        lock(session, f"attempt:subject:{subject_hash}")
        lock(session, f"attempt:address:{address_hash}")

        def require_room(rule: ColumnElement[bool], allowed: int, window: timedelta) -> int:
            used, oldest = session.execute(
                select(func.count(), func.min(Attempt.created_at)).where(
                    rule,
                    Attempt.kind == kind,
                    Attempt.created_at > now - window,
                    Attempt.succeeded.is_(False),
                )
            ).one()
            if used >= allowed:
                raise TooManyRequests(int((oldest + window - now).total_seconds()) + 1)
            return int(used)

        same_subject = Attempt.subject_hash == subject_hash
        if kind is AttemptKind.CODE_REQUEST:
            require_room(same_subject, 1, RESEND_AFTER)
        require_room(same_subject, limit.per_subject, limit.window)
        require_room(Attempt.address_hash == address_hash, limit.per_address, limit.window)
        if kind is AttemptKind.CODE_REQUEST:
            _watch_spending(services, session)
        attempt = Attempt(
            id=new_id(),
            user_account_id=user_id,
            kind=kind,
            subject_hash=subject_hash,
            address_hash=address_hash,
            succeeded=False,
            created_at=now,
        )
        session.add(attempt)
        return attempt.id


def _watch_spending(services: IdentityServices, session: Session) -> None:
    window, now = timedelta(hours=1), services.clock.now()
    sent = session.scalar(
        select(func.count()).where(
            Attempt.kind == AttemptKind.CODE_REQUEST, Attempt.created_at > now - window
        )
    )
    if sent is not None and sent >= services.code_budget.alarm:
        log.error("code_volume_high", sent_last_hour=sent)
        if sent >= services.code_budget.stop:
            raise TooManyRequests(int(window.total_seconds()))


def forgive_attempt(session: Session, attempt_id: uuid.UUID) -> None:
    """A successful attempt does not count towards the limit."""
    session.execute(update(Attempt).where(Attempt.id == attempt_id).values(succeeded=True))
