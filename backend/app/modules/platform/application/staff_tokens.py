from collections.abc import Callable
from typing import Any

import jwt

from app.core.errors import Unavailable
from app.core.logging import get_logger

log = get_logger(__name__)

ALGORITHMS = ["RS256", "ES256"]
LEEWAY_SECONDS = 30


class StaffTokens:
    """Reads identity tokens of the company identity provider (OpenID Connect).

    `find_key` returns the provider's public key for a token.
    """

    def __init__(self, *, issuer: str, audience: str, find_key: Callable[[str], Any]) -> None:
        self._issuer = issuer
        self._audience = audience
        self._find_key = find_key

    def read_subject(self, token: str) -> str | None:
        try:
            claims = jwt.decode(
                token,
                self._find_key(token),
                algorithms=ALGORITHMS,
                audience=self._audience,
                issuer=self._issuer,
                leeway=LEEWAY_SECONDS,
                options={"require": ["exp", "iat", "sub"]},
            )
        except jwt.PyJWKClientConnectionError as error:
            log.exception("identity_provider_unreachable")
            raise Unavailable from error
        except jwt.PyJWTError, ValueError:
            return None
        return str(claims["sub"])
