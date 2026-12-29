"""What people can see and change about their own account."""

import uuid
from dataclasses import dataclass, field

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.errors import Conflict, FieldError, Invalid
from app.modules.audit.public import Change
from app.modules.identity.application.codes import CodeRefused, SentCode, send_code, use_code
from app.modules.identity.application.limits import lock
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
from app.modules.identity.application.sign_in import find_account, set_contact
from app.modules.identity.domain.contact import Contact, ContactKind
from app.modules.identity.infrastructure.tables import Credential, UserAccount
from app.shared.identifiers import new_id


class ContactInUse(Conflict):
    code = "account.contact_in_use"
    title = "Another account already uses this contact"


class EmailNeeded(Conflict):
    code = "account.email_needed"
    title = "Add an email address first. You sign in with it and the password"


@dataclass(frozen=True)
class Profile:
    id: uuid.UUID
    phone: str | None = field(repr=False)
    email: str | None = field(repr=False)
    has_password: bool
    has_authenticator: bool


def read_profile(services: IdentityServices, user: SignedInUser) -> Profile:
    with services.database.transaction() as session:
        account = session.get_one(UserAccount, user.user_id)
        contacts = contacts_of(services, account)
        phone, email = contacts.get(ContactKind.PHONE), contacts.get(ContactKind.EMAIL)
        return Profile(
            id=account.id,
            phone=phone.value if phone else None,
            email=email.value if email else None,
            has_password=_current_password(session, account.id) is not None,
            has_authenticator=active_authenticator(session, account.id) is not None,
        )


def _current_password(session: Session, user_id: uuid.UUID) -> Credential | None:
    return session.scalar(
        select(Credential).where(
            Credential.user_account_id == user_id,
            Credential.kind == "password",
            Credential.ended_at.is_(None),
        )
    )


def request_contact_change(
    services: IdentityServices, user: SignedInUser, contact: Contact
) -> SentCode:
    """Says nothing about whether another account uses the contact. Only its holder learns that."""
    with services.database.transaction() as session:
        require_recent_proof(services, session, user)
    return send_code(services, user.caller, contact, changing_account=user.user_id)


def confirm_contact_change(
    services: IdentityServices, user: SignedInUser, challenge_id: uuid.UUID, code: str
) -> None:
    with services.database.transaction() as session:
        require_recent_proof(services, session, user)
        contact = use_code(services, session, challenge_id, code, changing_account=user.user_id)
        if contact is not None:
            lock(session, f"account:{services.contact_hash(contact)}")
            account = session.get_one(UserAccount, user.user_id, with_for_update=True)
            owner = find_account(services, session, contact)
            if owner is not None and owner.id != account.id:
                raise ContactInUse
            before = contacts_of(services, account)
            old = before.get(contact.kind)
            set_contact(services, account, contact)
            account.updated_at = services.clock.now()
            audit(
                services,
                session,
                account.id,
                user.caller.request_id,
                "identity.user_account.contact_changed",
                changes={
                    contact.kind.value: Change(
                        old.value if old else None, contact.value, sensitive=True
                    )
                },
            )
            end_other_sessions(services, session, user, "contact_changed")
    if contact is None:
        raise CodeRefused
    # To the old contacts: whoever took over the account does not control those.
    for previous in before.values():
        alert(services, user.user_id, previous, "contact_changed")


def set_password(services: IdentityServices, user: SignedInUser, password: str) -> None:
    with services.database.transaction() as session:
        require_recent_proof(services, session, user)
        if session.get_one(UserAccount, user.user_id).email_hash is None:
            raise EmailNeeded
    if services.breached.contains(password):
        raise Invalid(
            fields=[
                FieldError(
                    "body.password",
                    "password_breached",
                    "This password is known from a data breach. Choose another one",
                )
            ]
        )
    hashed = services.passwords.hash(password)
    now = services.clock.now()
    with services.database.transaction() as session:
        account = session.get_one(UserAccount, user.user_id, with_for_update=True)
        session.execute(
            update(Credential)
            .where(
                Credential.user_account_id == user.user_id,
                Credential.kind == "password",
                Credential.ended_at.is_(None),
            )
            .values(ended_at=now, secret=None)
        )
        session.add(
            Credential(
                id=new_id(),
                user_account_id=user.user_id,
                kind="password",
                secret=hashed,
                confirmed_at=now,
                created_at=now,
            )
        )
        audit(
            services,
            session,
            user.user_id,
            user.caller.request_id,
            "identity.credential.password_set",
        )
        end_other_sessions(services, session, user, "password_changed")
        contact = alert_contact(services, account)
    alert(services, user.user_id, contact, "password_changed")
