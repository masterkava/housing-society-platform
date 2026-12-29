from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError


class Passwords:
    """Argon2id with one of the settings recommended by the OWASP password storage guide."""

    def __init__(self) -> None:
        self._hasher = PasswordHasher(
            time_cost=2, memory_cost=19 * 1024, parallelism=1, type=Type.ID
        )
        self._nobody = self._hasher.hash("no account has this password")

    def hash(self, password: str) -> str:
        return self._hasher.hash(password)

    def matches(self, password: str, stored: str | None) -> bool:
        """Does the same work when there is no password, so that the time taken tells nothing."""
        try:
            self._hasher.verify(stored or self._nobody, password)
        except VerificationError, InvalidHashError:
            return False
        return stored is not None
