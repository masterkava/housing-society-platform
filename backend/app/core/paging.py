import uuid
from collections.abc import Callable

from app.core.errors import FieldError, Invalid
from app.shared.pagination import InvalidCursor, decode_cursor, decode_key_cursor


def _read[T](decode: Callable[[str], T], cursor: str) -> T:
    """The refusal that every list gives for a cursor it did not make."""
    try:
        return decode(cursor)
    except InvalidCursor as error:
        raise Invalid(
            fields=[FieldError("query.cursor", "cursor_invalid", "Unknown cursor")]
        ) from error


def id_from_cursor(cursor: str) -> uuid.UUID:
    return _read(decode_cursor, cursor)


def key_from_cursor(cursor: str) -> tuple[str, uuid.UUID]:
    return _read(decode_key_cursor, cursor)
