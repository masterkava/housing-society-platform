import ipaddress
import uuid
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy.orm import Session

from app.core.access import Principal
from app.core.clock import Clock
from app.core.crypto import FieldCipher, KeyedHash
from app.core.database import Database
from app.modules.audit.public import Change, record_account_audit
from app.modules.identity.application.access_tokens import AccessTokens
from app.modules.identity.application.contact_vault import ContactVault
from app.modules.identity.application.passwords import Passwords
from app.modules.identity.domain.contact import Contact, ContactKind
from app.modules.identity.infrastructure.tables import UserAccount
from app.modules.notifications.public import AccountMessage, AccountMessenger, Channel

CHANNELS = {ContactKind.PHONE: Channel.SMS, ContactKind.EMAIL: Channel.EMAIL}


class BreachedPasswords(Protocol):
    """Port for a list of passwords known from data breaches."""

    def contains(self, password: str) -> bool: ...


@dataclass(frozen=True)
class CodeBudget:
    alarm: int
    stop: int


@dataclass(frozen=True)
class IdentityServices:
    """What the use cases of this module need. `database` is connected as the `identity` role."""

    database: Database
    clock: Clock
    cipher: FieldCipher
    hashes: KeyedHash
    tokens: AccessTokens
    passwords: Passwords
    breached: BreachedPasswords
    messenger: AccountMessenger
    code_budget: CodeBudget

    def contact_hash(self, contact: Contact) -> str:
        return ContactVault(self.cipher, self.hashes).hash(contact)


@dataclass(frozen=True)
class Caller:
    """Where a request comes from, before anybody is signed in."""

    address: str
    request_id: str


@dataclass(frozen=True)
class SignedInUser:
    """A person whose token and session were both checked."""

    principal: Principal
    caller: Caller

    @property
    def user_id(self) -> uuid.UUID:
        return self.principal.user_id

    @property
    def session_id(self) -> uuid.UUID:
        return self.principal.session_id


def address_group(address: str) -> str:
    """One IPv6 customer has a whole /64, so single addresses would make a limit useless."""
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return address
    if isinstance(parsed, ipaddress.IPv6Address):
        if parsed.ipv4_mapped is not None:
            return str(parsed.ipv4_mapped)
        return str(ipaddress.ip_network((parsed, 64), strict=False))
    return str(parsed)


def contacts_of(services: IdentityServices, account: UserAccount) -> dict[ContactKind, Contact]:
    stored = {
        ContactKind.PHONE: account.phone_encrypted,
        ContactKind.EMAIL: account.email_encrypted,
    }
    return {
        kind: Contact(kind, services.cipher.decrypt(value))
        for kind, value in stored.items()
        if value is not None
    }


def alert(services: IdentityServices, user_id: uuid.UUID, contact: Contact, template: str) -> None:
    """Tells a person about a security event. Call it after the change has been committed: the
    change stands even if the message cannot be sent."""
    services.messenger.send(
        AccountMessage(CHANNELS[contact.kind], template, contact.value), user_id
    )


def alert_contact(services: IdentityServices, account: UserAccount) -> Contact:
    """Email if there is one, because it costs less than an SMS."""
    contacts = contacts_of(services, account)
    return contacts.get(ContactKind.EMAIL) or contacts[ContactKind.PHONE]


def audit(
    services: IdentityServices,
    session: Session,
    user_id: uuid.UUID,
    request_id: str,
    action: str,
    *,
    session_id: uuid.UUID | None = None,
    changes: dict[str, Change] | None = None,
    reason: str | None = None,
) -> None:
    record_account_audit(
        session,
        services.clock,
        user_account_id=user_id,
        action=action,
        object_type="identity.session" if session_id else "identity.user_account",
        object_id=session_id or user_id,
        changes=changes,
        reason=reason,
        request_id=request_id,
    )
