import uuid


def new_id() -> uuid.UUID:
    """UUIDv7 (ADR-022): unique everywhere and sorted by creation time."""
    return uuid.uuid7()
