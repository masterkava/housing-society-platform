"""Protection of single values that must stay unreadable in the database and its backups."""

import base64
import hashlib
import hmac
from collections.abc import Sequence

from cryptography.fernet import Fernet, MultiFernet

MIN_KEY_LENGTH = 32


def _require_strong(key: str) -> bytes:
    if len(key) < MIN_KEY_LENGTH:
        raise ValueError(f"A key needs at least {MIN_KEY_LENGTH} characters")
    return key.encode()


class FieldCipher:
    """Authenticated encryption. The first key encrypts and every key decrypts, so that a new key
    can be put in front while old values stay readable."""

    def __init__(self, keys: Sequence[str]) -> None:
        self._fernet = MultiFernet(
            [
                Fernet(base64.urlsafe_b64encode(hashlib.sha256(_require_strong(key)).digest()))
                for key in keys
            ]
        )

    def encrypt(self, value: str) -> str:
        return self._fernet.encrypt(value.encode()).decode()

    def decrypt(self, value: str) -> str:
        return self._fernet.decrypt(value.encode()).decode()


class KeyedHash:
    """Finds or compares a value that is not stored readably.

    A plain hash of a phone number or a six-digit code can be undone by trying them all. Without
    the key that is not possible. The key cannot be changed without rewriting every stored hash.
    """

    def __init__(self, key: str) -> None:
        self._key = _require_strong(key)

    def of(self, purpose: str, value: str) -> str:
        return hmac.new(self._key, f"{purpose}\0{value}".encode(), hashlib.sha256).hexdigest()

    def matches(self, purpose: str, value: str, stored: str) -> bool:
        return hmac.compare_digest(self.of(purpose, value), stored)
