import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import Invalid, PermissionDenied
from app.modules.identity.application.codes import CodeRefused, use_code
from app.modules.identity.application.limits import forgive_attempt, lock, reserve_attempt
from app.modules.identity.application.services import Caller, IdentityServices, audit
from app.modules.identity.application.sessions import (
    Device,
    SignedIn,
    end_all_sessions,
    start_session,
)
from app.modules.identity.domain.contact import Contact, ContactKind
from app.modules.identity.domain.rules import NUMBER_TRUSTED_FOR, AttemptKind
from app.modules.identity.infrastructure.tables import Credential, UserAccount, UserSession
from app.shared.identifiers import new_id


class PasswordRefused(Invalid):
    code = "auth.password_refused"
    title = "The email or password is wrong"


class AccountDisabled(PermissionDenied):
    code = "auth.account_disabled"
    title = "This account is disabled"


def sign_in_with_code(
    services: IdentityServices, caller: Caller, challenge_id: uuid.UUID, code: str, device: Device
) -> SignedIn:
    """Proving a phone number or address is enough to get an account.

    An account alone gives access to nothing. That needs a membership in a society.
    """
    with services.database.transaction() as session:
        contact = use_code(services, session, challenge_id, code)
        if contact is not None:
            account = _find_or_create(services, session, caller, contact)
            if account.status == "active":
                return start_session(
                    services, session, caller, account.id, device, method=f"code:{contact.kind}"
                )
    if contact is None:
        raise CodeRefused
    raise AccountDisabled


def find_account(
    services: IdentityServices, session: Session, contact: Contact
) -> UserAccount | None:
    column = UserAccount.phone_hash if contact.kind is ContactKind.PHONE else UserAccount.email_hash
    return session.scalar(
        select(UserAccount).where(
            column == services.contact_hash(contact), UserAccount.status != "closed"
        )
    )


def _find_or_create(
    services: IdentityServices, session: Session, caller: Caller, contact: Contact
) -> UserAccount:
    # Two first sign-ins at the same moment must not create two accounts.
    lock(session, f"account:{services.contact_hash(contact)}")
    account = find_account(services, session, contact)
    if account is not None and _may_belong_to_somebody_else(services, session, account, contact):
        _release_phone(services, session, caller, account)
        account = None
    if account is None:
        now = services.clock.now()
        account = UserAccount(id=new_id(), status="active", created_at=now, updated_at=now)
        set_contact(services, account, contact)
        session.add(account)
        session.flush()
        audit(services, session, account.id, caller.request_id, "identity.user_account.created")
    return account


def _may_belong_to_somebody_else(
    services: IdentityServices, session: Session, account: UserAccount, contact: Contact
) -> bool:
    """Whether nobody has used the account for so long that the number may have a new holder."""
    if contact.kind is not ContactKind.PHONE or account.status != "active":
        return False
    last_used = session.scalar(
        select(func.max(UserSession.last_used_at)).where(UserSession.user_account_id == account.id)
    )
    return services.clock.now() - (last_used or account.updated_at) > NUMBER_TRUSTED_FOR


def _release_phone(
    services: IdentityServices, session: Session, caller: Caller, account: UserAccount
) -> None:
    """The holder of the number gets a new, empty account. The old one keeps its memberships, and
    its owner can still reach it by email. Otherwise a society has to invite the person again."""
    if account.email_hash is None:
        account.status = "closed"
    else:
        account.phone_hash = account.phone_encrypted = None
    account.updated_at = services.clock.now()
    end_all_sessions(services, session, account.id, "number_released")
    audit(
        services,
        session,
        account.id,
        caller.request_id,
        "identity.user_account.number_released",
    )
    session.flush()


def set_contact(services: IdentityServices, account: UserAccount, contact: Contact) -> None:
    hashed, encrypted = services.contact_hash(contact), services.cipher.encrypt(contact.value)
    if contact.kind is ContactKind.PHONE:
        account.phone_hash, account.phone_encrypted = hashed, encrypted
    else:
        account.email_hash, account.email_encrypted = hashed, encrypted


def sign_in_with_password(
    services: IdentityServices, caller: Caller, email: Contact, password: str, device: Device
) -> SignedIn:
    attempt = reserve_attempt(
        services,
        AttemptKind.PASSWORD,
        subject=services.contact_hash(email),
        address=caller.address,
    )
    with services.database.transaction() as session:
        account = find_account(services, session, email)
        stored = session.scalar(
            select(Credential.secret).where(
                Credential.user_account_id == (account.id if account else None),
                Credential.kind == "password",
                Credential.ended_at.is_(None),
            )
        )
    # Hashing is slow on purpose, so no transaction is held open meanwhile.
    if not services.passwords.matches(password, stored) or account is None:
        raise PasswordRefused
    with services.database.transaction() as session:
        # The password may have been changed, or the account disabled, during the check.
        current = session.scalar(
            select(Credential.id)
            .join(UserAccount, UserAccount.id == Credential.user_account_id)
            .where(
                Credential.user_account_id == account.id,
                Credential.secret == stored,
                UserAccount.status == "active",
            )
        )
        if current is None:
            raise AccountDisabled if account.status != "active" else PasswordRefused
        forgive_attempt(session, attempt)
        return start_session(services, session, caller, account.id, device, method="password")
