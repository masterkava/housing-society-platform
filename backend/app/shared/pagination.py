import base64
import binascii
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 100


class InvalidCursor(ValueError):
    pass


def encode_cursor(last_id: uuid.UUID) -> str:
    return base64.urlsafe_b64encode(last_id.bytes).decode().rstrip("=")


def decode_cursor(cursor: str) -> uuid.UUID:
    try:
        return uuid.UUID(bytes=base64.b64decode(cursor + "==", altchars=b"-_", validate=True))
    except (binascii.Error, ValueError) as error:
        raise InvalidCursor from error


def encode_key_cursor(key: str, last_id: uuid.UUID) -> str:
    """For a list sorted by a text. The id decides between equal texts."""
    return base64.urlsafe_b64encode(last_id.bytes + key.encode()).decode().rstrip("=")


def decode_key_cursor(cursor: str) -> tuple[str, uuid.UUID]:
    try:
        raw = base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
        return raw[16:].decode(), uuid.UUID(bytes=raw[:16])
    except (binascii.Error, ValueError) as error:
        raise InvalidCursor from error


@dataclass(frozen=True)
class Page[T]:
    items: Sequence[T]
    next_cursor: str | None
