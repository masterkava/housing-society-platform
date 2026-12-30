from dataclasses import dataclass, field

from app.core.crypto import FieldCipher, KeyedHash
from app.modules.identity.domain.contact import Contact, ContactKind


@dataclass(frozen=True)
class ProtectedContact:
    """A contact in the form in which it may be stored."""

    kind: ContactKind
    hash: str = field(repr=False)
    encrypted: str = field(repr=False)


class ContactVault:
    """Protects contacts the same way everywhere, so that equal contacts can be matched."""

    def __init__(self, cipher: FieldCipher, hashes: KeyedHash) -> None:
        self._cipher = cipher
        self._hashes = hashes

    def hash(self, contact: Contact) -> str:
        return self._hashes.of(f"contact:{contact.kind}", contact.value)

    def protect(self, contact: Contact) -> ProtectedContact:
        return ProtectedContact(
            contact.kind, self.hash(contact), self._cipher.encrypt(contact.value)
        )

    def protect_text(self, value: str) -> str:
        """Something else that nobody may read in the database, such as a bank account."""
        return self._cipher.encrypt(value)

    def reveal(self, encrypted: str) -> str:
        """The full number or address. The caller decides who may see it."""
        return self._cipher.decrypt(encrypted)

    def hint(self, kind: str, encrypted: str) -> str:
        """Enough to recognise a typing mistake, too little to call or write."""
        value = self.reveal(encrypted)
        if kind == ContactKind.PHONE:
            return f"••••••{value[-4:]}"
        name, _, domain = value.partition("@")
        return f"{name[0]}•••@{domain}"
