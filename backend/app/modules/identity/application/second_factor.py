"""Authenticator app and recovery codes."""

import secrets
import uuid
from dataclasses import dataclass, field
from datetime import datetime

import pyotp
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.errors import Conflict
from app.modules.identity.application.codes import CodeRefused
from app.modules.identity.application.limits import forgive_attempt, reserve_attempt
from app.modules.identity.application.services import (
    IdentityServices,
    SignedInUser,
    alert,
    alert_contact,
    audit,
    contacts_of,
)
from app.modules.identity.application.sessions import (
    active_authenticator,
    end_other_sessions,
    require_recent_proof,
)
from app.modules.identity.domain.rules import RECOVERY_CODES, AttemptKind
from app.modules.identity.infrastructure.tables import Credential, UserAccount, UserSession
from app.shared.identifiers import new_id

# Shown in the authenticator app. To be replaced by the product name (PO-19).
ISSUER = "Housing Society Platform"
_STEP_SECONDS = 30
# No letters or digits that look alike.
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


class AuthenticatorExists(Conflict):
    code = "account.authenticator_exists"
    title = "Remove the current authenticator app first"


class NoAuthenticator(Conflict):
    code = "account.no_authenticator"
    title = "No authenticator app is set up"


@dataclass(frozen=True)
class NewAuthenticator:
    secret: str = field(repr=False)
    uri: str = field(repr=False)


def begin_authenticator(services: IdentityServices, user: SignedInUser) -> NewAuthenticator:
    """The secret counts only after its first code was entered."""
    secret, now = pyotp.random_base32(), services.clock.now()
    with services.database.transaction() as session:
        require_recent_proof(services, session, user)
        account = session.get_one(UserAccount, user.user_id, with_for_update=True)
        if active_authenticator(session, user.user_id) is not None:
            raise AuthenticatorExists
        _end_credentials(session, user.user_id, ["totp"], now)
        session.add(
            Credential(
                id=new_id(),
                user_account_id=user.user_id,
                kind="totp",
                secret=services.cipher.encrypt(secret),
                created_at=now,
            )
        )
        contact = next(iter(contacts_of(services, account).values()))
    uri = pyotp.TOTP(secret).provisioning_uri(name=contact.value, issuer_name=ISSUER)
    return NewAuthenticator(secret, uri)


def confirm_authenticator(services: IdentityServices, user: SignedInUser, code: str) -> list[str]:
    """Returns the recovery codes. They are shown once and stored only as hashes."""
    attempt = _reserve(services, user)
    codes = ["".join(secrets.choice(_ALPHABET) for _ in range(12)) for _ in range(RECOVERY_CODES)]
    now = services.clock.now()
    with services.database.transaction() as session:
        require_recent_proof(services, session, user)
        account = session.get_one(UserAccount, user.user_id, with_for_update=True)
        pending = session.scalar(
            select(Credential)
            .where(
                Credential.user_account_id == user.user_id,
                Credential.kind == "totp",
                Credential.confirmed_at.is_(None),
                Credential.ended_at.is_(None),
            )
            .with_for_update()
        )
        if pending is None:
            raise NoAuthenticator
        if not _accept(services, pending, code, now):
            raise CodeRefused
        pending.confirmed_at = now
        session.add_all(
            Credential(
                id=new_id(),
                user_account_id=user.user_id,
                kind="recovery_code",
                secret=_hash(services, user.user_id, recovery),
                confirmed_at=now,
                created_at=now,
            )
            for recovery in codes
        )
        session.get_one(UserSession, user.session_id).second_factor_at = now
        forgive_attempt(session, attempt)
        audit(
            services,
            session,
            user.user_id,
            user.caller.request_id,
            "identity.credential.authenticator_added",
        )
        end_other_sessions(services, session, user, "authenticator_added")
        contact = alert_contact(services, account)
    alert(services, user.user_id, contact, "authenticator_added")
    return [f"{code[:4]}-{code[4:8]}-{code[8:]}" for code in codes]


def step_up(services: IdentityServices, user: SignedInUser, code: str) -> None:
    """Confirms the person again with an authenticator code or an unused recovery code."""
    attempt = _reserve(services, user)
    now, used_recovery = services.clock.now(), False
    with services.database.transaction() as session:
        authenticator = active_authenticator(session, user.user_id)
        if authenticator is None:
            raise NoAuthenticator
        if not _accept(services, authenticator, code, now):
            used_recovery = _use_recovery_code(services, session, user.user_id, code, now)
            if not used_recovery:
                raise CodeRefused
        session.get_one(UserSession, user.session_id).second_factor_at = now
        forgive_attempt(session, attempt)
        audit(
            services,
            session,
            user.user_id,
            user.caller.request_id,
            "identity.session.stepped_up",
            session_id=user.session_id,
            reason="recovery_code" if used_recovery else "authenticator",
        )
        contact = alert_contact(services, session.get_one(UserAccount, user.user_id))
    if used_recovery:
        alert(services, user.user_id, contact, "recovery_code_used")


def remove_authenticator(services: IdentityServices, user: SignedInUser) -> None:
    with services.database.transaction() as session:
        account = session.get_one(UserAccount, user.user_id, with_for_update=True)
        if active_authenticator(session, user.user_id) is None:
            raise NoAuthenticator
        require_recent_proof(services, session, user)
        _end_credentials(session, user.user_id, ["totp", "recovery_code"], services.clock.now())
        audit(
            services,
            session,
            user.user_id,
            user.caller.request_id,
            "identity.credential.authenticator_removed",
        )
        contact = alert_contact(services, account)
    alert(services, user.user_id, contact, "authenticator_removed")


def _reserve(services: IdentityServices, user: SignedInUser) -> uuid.UUID:
    return reserve_attempt(
        services,
        AttemptKind.SECOND_FACTOR,
        subject=str(user.user_id),
        address=user.caller.address,
        user_id=user.user_id,
    )


def _accept(
    services: IdentityServices, authenticator: Credential, code: str, now: datetime
) -> bool:
    """Allows for a clock that is one step off, and never takes the same code twice."""
    assert authenticator.secret is not None  # noqa: S101  # a check constraint of the table
    totp = pyotp.TOTP(services.cipher.decrypt(authenticator.secret), interval=_STEP_SECONDS)
    current = int(now.timestamp()) // _STEP_SECONDS
    for step in (current - 1, current, current + 1):
        if pyotp.utils.strings_equal(totp.generate_otp(step), code):
            if authenticator.last_used_step is not None and step <= authenticator.last_used_step:
                return False
            authenticator.last_used_step = step
            return True
    return False


def _use_recovery_code(
    services: IdentityServices, session: Session, user_id: uuid.UUID, code: str, now: datetime
) -> bool:
    normal = code.replace("-", "").replace(" ", "").upper()
    used = session.scalar(
        update(Credential)
        .where(
            Credential.user_account_id == user_id,
            Credential.kind == "recovery_code",
            Credential.secret == _hash(services, user_id, normal),
        )
        .values(ended_at=now, secret=None)
        .returning(Credential.id)
    )
    return used is not None


def _hash(services: IdentityServices, user_id: uuid.UUID, recovery_code: str) -> str:
    return services.hashes.of("recovery_code", f"{user_id}:{recovery_code}")


def _end_credentials(session: Session, user_id: uuid.UUID, kinds: list[str], now: datetime) -> None:
    session.execute(
        update(Credential)
        .where(
            Credential.user_account_id == user_id,
            Credential.kind.in_(kinds),
            Credential.ended_at.is_(None),
        )
        .values(ended_at=now, secret=None)
    )
