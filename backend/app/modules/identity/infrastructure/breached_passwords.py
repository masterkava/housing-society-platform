import hashlib
import urllib.request

from app.core.logging import get_logger

log = get_logger(__name__)

RANGE_URL = "https://api.pwnedpasswords.com/range/"
TIMEOUT_SECONDS = 3


class PwnedPasswords:
    """Asks the Pwned Passwords list. Only the first five characters of a hash are sent, which
    fit hundreds of passwords, and padding hides the size of the answer."""

    def __init__(self, range_url: str = RANGE_URL) -> None:
        self._range_url = range_url

    def contains(self, password: str) -> bool:
        # SHA-1 is what the list is indexed by. It does not protect anything here.
        digest = hashlib.sha1(password.encode(), usedforsecurity=False).hexdigest().upper()
        prefix, suffix = digest[:5], digest[5:]
        request = urllib.request.Request(  # noqa: S310  # the address is ours, not the user's
            f"{self._range_url}{prefix}",
            headers={"Add-Padding": "true", "User-Agent": "password-check"},
        )
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
                lines: list[str] = response.read().decode().splitlines()
        except OSError, ValueError:
            # An outage must not stop people from changing a password that is no longer safe.
            log.warning("breached_passwords_unavailable")
            return False
        for line in lines:
            found, _, count = line.partition(":")
            if found == suffix:
                # Padding lines have a count of zero.
                return count.strip() != "0"
        return False
