import uuid

from app.core.errors import FieldError, Invalid
from app.shared.pagination import InvalidCursor, decode_cursor


def id_from_cursor(cursor: str) -> uuid.UUID:
    """The cursor of a request, or the refusal that every list gives for a bad one."""
    try:
        return decode_cursor(cursor)
    except InvalidCursor as error:
        raise Invalid(
            fields=[FieldError("query.cursor", "cursor_invalid", "Unknown cursor")]
        ) from error
