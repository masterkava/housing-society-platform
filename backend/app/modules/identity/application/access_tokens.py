import hashlib
import uuid
from collections.abc import Sequence
from datetime import datetime

import jwt

from app.core.access import Principal
from app.core.crypto import MIN_KEY_LENGTH
from app.modules.identity.domain.rules import ACCESS_TOKEN_LIFETIME

# The platform console will have an issuer of its own, so neither accepts the other's tokens.
ISSUER = "hsp-identity"
AUDIENCE = "hsp-society-api"
ALGORITHM = "HS256"


class AccessTokens:
    """Short-lived tokens that name a user and a session, and nothing else."""

    def __init__(self, keys: Sequence[str]) -> None:
        if not keys or any(len(key) < MIN_KEY_LENGTH for key in keys):
            raise ValueError(f"A key needs at least {MIN_KEY_LENGTH} characters")
        self._keys = {hashlib.sha256(key.encode()).hexdigest()[:16]: key for key in keys}
        self._current = next(iter(self._keys))

    def issue(self, principal: Principal, now: datetime) -> str:
        return jwt.encode(
            {
                "iss": ISSUER,
                "aud": AUDIENCE,
                "sub": str(principal.user_id),
                "sid": str(principal.session_id),
                "iat": int(now.timestamp()),
                "exp": int((now + ACCESS_TOKEN_LIFETIME).timestamp()),
            },
            self._keys[self._current],
            algorithm=ALGORITHM,
            headers={"kid": self._current},
        )

    def read(self, token: str, now: datetime) -> Principal | None:
        try:
            key = self._keys[jwt.get_unverified_header(token)["kid"]]
            claims = jwt.decode(
                token,
                key,
                algorithms=[ALGORITHM],
                audience=AUDIENCE,
                issuer=ISSUER,
                # Time is compared below, with the injected clock.
                options={
                    "require": ["exp", "iat", "sub", "sid"],
                    "verify_exp": False,
                    "verify_iat": False,
                },
            )
            if now.timestamp() >= int(claims["exp"]):
                return None
            return Principal(uuid.UUID(claims["sub"]), uuid.UUID(claims["sid"]))
        except jwt.InvalidTokenError, KeyError, TypeError, ValueError:
            return None
