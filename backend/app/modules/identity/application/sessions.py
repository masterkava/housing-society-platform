import hashlib
import secrets
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.access import Principal
from app.core.clock import Clock
from app.core.errors import NotFound, StepUpNeeded, Unauthenticated
from app.core.logging import get_logger
from app.modules.identity.application.access_tokens import AccessTokens
from app.modules.identity.application.services import (
    Caller,
    IdentityServices,
    SignedInUser,
    alert,
    alert_contact,
    audit,
)
from app.modules.identity.domain.rules import (
    ACCESS_TOKEN_LIFETIME,
    REFRESH_GRACE,
    SESSION_IDLE,
    STEP_UP_LIFETIME,
    ClientKind,
)
from app.modules.identity.infrastructure.tables import (
    Credential,
    RefreshToken,
    UserAccount,
    UserSession,
)
from app.shared.identifiers import new_id

log = get_logger(__name__)


class RefreshRefused(Unauthenticated):
    code = "auth.session_ended"
    title = "Your session has ended. Sign in again"


@dataclass(frozen=True)
class Device:
    client: ClientKind
    label: str | None


@dataclass(frozen=True)
class SignedIn:
    user_id: uuid.UUID
    session_id: uuid.UUID
    client: ClientKind
    access_token: str = field(repr=False)
    access_token_expires_in: int
    refresh_token: str = field(repr=False)
    refresh_token_expires_in: int


class SessionAuthenticator:
    """Implements the kernel's `Authenticator`. It works with the `app` role as well."""

    def __init__(self, tokens: AccessTokens, clock: Clock) -> None:
        self._tokens = tokens
        self._clock = clock

    def authenticate(self, access_token: str) -> Principal | None:
        return self._tokens.read(access_token, self._clock.now())

    def is_session_active(self, session: Session, principal: Principal) -> bool:
        found = session.scalar(
            select(UserSession.id)
            .join(UserAccount, UserAccount.id == UserSession.user_account_id)
            .where(
                UserSession.id == principal.session_id,
                UserSession.user_account_id == principal.user_id,
                UserSession.ended_at.is_(None),
                UserSession.expires_at > self._clock.now(),
                UserAccount.status == "active",
            )
        )
        return found is not None


def start_session(
    services: IdentityServices,
    session: Session,
    caller: Caller,
    user_id: uuid.UUID,
    device: Device,
    *,
    method: str,
) -> SignedIn:
    now = services.clock.now()
    row = UserSession(
        id=new_id(),
        user_account_id=user_id,
        client=device.client,
        device_label=device.label,
        created_at=now,
        last_used_at=now,
        expires_at=now + SESSION_IDLE[device.client],
    )
    session.add(row)
    session.flush()
    audit(
        services,
        session,
        user_id,
        caller.request_id,
        "identity.session.started",
        session_id=row.id,
        reason=method,
    )
    return _issue(services, session, row, previous=None)


def _issue(
    services: IdentityServices,
    session: Session,
    row: UserSession,
    previous: RefreshToken | None,
) -> SignedIn:
    now, token = services.clock.now(), secrets.token_urlsafe(32)
    session.flush()
    session.add(
        RefreshToken(
            id=new_id(),
            user_account_id=row.user_account_id,
            session_id=row.id,
            token_hash=_hash(token),
            previous_id=previous.id if previous else None,
            created_at=now,
        )
    )
    client = ClientKind(row.client)
    return SignedIn(
        user_id=row.user_account_id,
        session_id=row.id,
        client=client,
        access_token=services.tokens.issue(Principal(row.user_account_id, row.id), now),
        access_token_expires_in=int(ACCESS_TOKEN_LIFETIME.total_seconds()),
        refresh_token=token,
        refresh_token_expires_in=int(SESSION_IDLE[client].total_seconds()),
    )


def _hash(token: str) -> str:
    # The token is 256 random bits, so a plain hash cannot be undone by guessing.
    return hashlib.sha256(token.encode()).hexdigest()


def refresh_session(services: IdentityServices, caller: Caller, token: str) -> SignedIn:
    """Exchanges a refresh token for a new one. The use of an old one ends the session."""
    now = services.clock.now()
    with services.database.transaction() as session:
        found = _find_by_token(session, token)
        if found is None:
            raise RefreshRefused
        row, account, presented = found
        if row.ended_at is not None or row.expires_at <= now or account.status != "active":
            raise RefreshRefused
        if presented.used_at is None or _retire_lost_answer(session, presented, now):
            presented.used_at = presented.used_at or now
            row.last_used_at = now
            row.expires_at = now + SESSION_IDLE[ClientKind(row.client)]
            return _issue(services, session, row, previous=presented)
        _end(row, now, "refresh_token_reused")
        audit(
            services,
            session,
            account.id,
            caller.request_id,
            "identity.session.ended",
            session_id=row.id,
            reason="refresh_token_reused",
        )
        contact = alert_contact(services, account)
    # Reached only for a reused token. The end of the session is committed before the refusal.
    log.warning("refresh_token_reused", session_id=row.id)
    alert(services, account.id, contact, "session_reused")
    raise RefreshRefused


def _find_by_token(
    session: Session, token: str
) -> tuple[UserSession, UserAccount, RefreshToken] | None:
    session_id = session.scalar(
        select(RefreshToken.session_id).where(RefreshToken.token_hash == _hash(token))
    )
    if session_id is None:
        return None
    # The session row is the lock of its family. The token is read again under that lock.
    row = session.scalars(
        select(UserSession).where(UserSession.id == session_id).with_for_update()
    ).one()
    account = session.get_one(UserAccount, row.user_account_id)
    presented = session.scalars(
        select(RefreshToken).where(RefreshToken.token_hash == _hash(token))
    ).one()
    return row, account, presented


def _retire_lost_answer(session: Session, presented: RefreshToken, now: datetime) -> bool:
    """Whether this repeat is explained by a lost answer: the token was exchanged a moment ago
    and its successor has never been used. The successor is then retired, so that only one
    token of the family is ever current."""
    if presented.used_at is None or now - presented.used_at > REFRESH_GRACE:
        return False
    successor = session.scalar(
        select(RefreshToken).where(
            RefreshToken.session_id == presented.session_id,
            RefreshToken.previous_id == presented.id,
            RefreshToken.used_at.is_(None),
        )
    )
    if successor is None:
        return False
    successor.used_at = now
    return True


def sign_out(services: IdentityServices, caller: Caller, token: str) -> None:
    """Ends the session of a refresh token. An unknown or ended one is not an error."""
    with services.database.transaction() as session:
        found = _find_by_token(session, token)
        if found is not None and found[0].ended_at is None:
            row = found[0]
            _end(row, services.clock.now(), "signed_out")
            audit(
                services,
                session,
                row.user_account_id,
                caller.request_id,
                "identity.session.ended",
                session_id=row.id,
                reason="signed_out",
            )


def _end(row: UserSession, now: datetime, reason: str) -> None:
    row.ended_at = now
    row.end_reason = reason


def list_sessions(services: IdentityServices, user: SignedInUser) -> Sequence[UserSession]:
    with services.database.transaction() as session:
        return session.scalars(
            select(UserSession)
            .where(
                UserSession.user_account_id == user.user_id,
                UserSession.ended_at.is_(None),
                UserSession.expires_at > services.clock.now(),
            )
            .order_by(UserSession.last_used_at.desc(), UserSession.id)
            .limit(100)
        ).all()


def end_session(services: IdentityServices, user: SignedInUser, session_id: uuid.UUID) -> None:
    with services.database.transaction() as session:
        row = session.scalar(
            select(UserSession)
            .where(UserSession.id == session_id, UserSession.user_account_id == user.user_id)
            .with_for_update()
        )
        if row is None:
            raise NotFound
        if row.ended_at is None:
            _end(row, services.clock.now(), "ended_by_user")
            audit(
                services,
                session,
                user.user_id,
                user.caller.request_id,
                "identity.session.ended",
                session_id=row.id,
                reason="ended_by_user",
            )


def end_other_sessions(
    services: IdentityServices, session: Session, user: SignedInUser, reason: str
) -> None:
    """Part of a change that a thief may have been able to make or may be shut out by."""
    ended = session.scalars(
        update(UserSession)
        .where(
            UserSession.user_account_id == user.user_id,
            UserSession.id != user.session_id,
            UserSession.ended_at.is_(None),
        )
        .values(ended_at=services.clock.now(), end_reason=reason)
        .returning(UserSession.id)
    ).all()
    for session_id in ended:
        audit(
            services,
            session,
            user.user_id,
            user.caller.request_id,
            "identity.session.ended",
            session_id=session_id,
            reason=reason,
        )


def end_all_sessions(
    services: IdentityServices, session: Session, user_id: uuid.UUID, reason: str
) -> None:
    session.execute(
        update(UserSession)
        .where(UserSession.user_account_id == user_id, UserSession.ended_at.is_(None))
        .values(ended_at=services.clock.now(), end_reason=reason)
    )


def active_authenticator(session: Session, user_id: uuid.UUID) -> Credential | None:
    return session.scalar(
        select(Credential)
        .where(
            Credential.user_account_id == user_id,
            Credential.kind == "totp",
            Credential.confirmed_at.is_not(None),
            Credential.ended_at.is_(None),
        )
        .with_for_update()
    )


def require_recent_proof(services: IdentityServices, session: Session, user: SignedInUser) -> None:
    """Before a change to the account itself.

    A person with an authenticator must have used it in the last minutes. Anybody else must have
    signed in in the last minutes. A stolen, older session is not enough.
    """
    row = session.get_one(UserSession, user.session_id)
    proven_at = (
        row.second_factor_at if active_authenticator(session, user.user_id) else row.created_at
    )
    if proven_at is None or services.clock.now() - proven_at > STEP_UP_LIFETIME:
        raise StepUpNeeded
