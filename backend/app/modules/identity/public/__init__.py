"""Public interface of the identity module."""

from app.modules.identity.application.contact_vault import ContactVault, ProtectedContact
from app.modules.identity.application.own_identity import (
    enter_own_contacts,
    require_recent_second_factor,
)
from app.modules.identity.application.sessions import SessionAuthenticator
from app.modules.identity.domain.contact import Contact, ContactKind, NotAContact

__all__ = [
    "Contact",
    "ContactKind",
    "ContactVault",
    "NotAContact",
    "ProtectedContact",
    "SessionAuthenticator",
    "enter_own_contacts",
    "require_recent_second_factor",
]
