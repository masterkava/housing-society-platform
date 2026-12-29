"""One-time codes, sent to a phone or an email address."""

import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import Invalid, Unavailable
from app.modules.identity.application.limits import reserve_attempt
from app.modules.identity.application.services import CHANNELS, Caller, IdentityServices
from app.modules.identity.domain.contact import Contact, ContactKind
from app.modules.identity.domain.rules import (
    CODE_ATTEMPTS,
    CODE_LIFETIME,
    RESEND_AFTER,
    AttemptKind,
)
from app.modules.identity.infrastructure.tables import OtpChallenge
from app.modules.notifications.public import AccountMessage
from app.shared.identifiers import new_id


class CodeRefused(Invalid):
    code = "auth.code_refused"
    title = "The code is wrong or no longer valid"


class CodeNotSent(Unavailable):
    code = "auth.code_not_sent"
    title = "The code could not be sent. Try again shortly"


@dataclass(frozen=True)
class SentCode:
    challenge_id: uuid.UUID
    expires_at: datetime
    resend_after_seconds: int


def send_code(
    services: IdentityServices,
    caller: Caller,
    contact: Contact,
    *,
    changing_account: uuid.UUID | None = None,
) -> SentCode:
    """Behaves the same whether or not the contact belongs to an account."""
    subject = services.contact_hash(contact)
    reserve_attempt(
        services, AttemptKind.CODE_REQUEST, subject=subject, address=caller.address,
        user_id=changing_account,
    )  # fmt: skip
    code, now = f"{secrets.randbelow(1_000_000):06d}", services.clock.now()
    challenge = OtpChallenge(
        id=new_id(),
        user_account_id=changing_account,
        purpose="contact_change" if changing_account else "sign_in",
        contact_kind=contact.kind,
        contact_encrypted=services.cipher.encrypt(contact.value),
        attempts=0,
        created_at=now,
        expires_at=now + CODE_LIFETIME,
    )
    challenge.code_hash = _hash(services, challenge.id, code)
    with services.database.transaction() as session:
        session.add(challenge)
    template = "contact_change_code" if changing_account else "sign_in_code"
    message = AccountMessage(CHANNELS[contact.kind], template, contact.value, {"code": code})
    if not services.messenger.send(message, changing_account):
        raise CodeNotSent
    return SentCode(challenge.id, challenge.expires_at, int(RESEND_AFTER.total_seconds()))


def use_code(
    services: IdentityServices,
    session: Session,
    challenge_id: uuid.UUID,
    code: str,
    *,
    changing_account: uuid.UUID | None = None,
) -> Contact | None:
    """The contact that was proven, or None.

    The caller must commit in both cases, because a wrong try has to stay counted.
    """
    now = services.clock.now()
    challenge = session.scalar(
        select(OtpChallenge).where(OtpChallenge.id == challenge_id).with_for_update()
    )
    if (
        challenge is None
        or challenge.user_account_id != changing_account
        or challenge.consumed_at is not None
        or challenge.expires_at <= now
        or challenge.attempts >= CODE_ATTEMPTS
    ):
        return None
    challenge.attempts += 1
    if not services.hashes.matches("code", f"{challenge.id}:{code}", challenge.code_hash):
        return None
    challenge.consumed_at = now
    return Contact(
        ContactKind(challenge.contact_kind), services.cipher.decrypt(challenge.contact_encrypted)
    )


def _hash(services: IdentityServices, challenge_id: uuid.UUID, code: str) -> str:
    return services.hashes.of("code", f"{challenge_id}:{code}")
