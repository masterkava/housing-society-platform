"""What the storage of files and the malware scan must be able to do.

Amazon S3 and any store that speaks its language can do all of this: signed uploads and downloads,
reading, writing and deleting by key. Never call any of it inside a database transaction, except
for signing, which only calculates.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from app.core.errors import Unavailable


class StorageFailed(Unavailable):
    code = "file.storage_unavailable"
    title = "Files cannot be stored or opened at the moment"


@dataclass(frozen=True)
class Upload:
    """How a client sends the bytes, straight to the storage."""

    url: str
    expires_at: datetime
    method: str = "PUT"
    headers: Mapping[str, str] = field(default_factory=dict)


class FileStore(Protocol):
    def sign_upload(self, key: str, *, content_type: str, size: int, until: datetime) -> Upload:
        """An upload of exactly this type and size, until then."""

    def sign_download(
        self, key: str, *, content_type: str, disposition: str, until: datetime
    ) -> str: ...

    def read(self, key: str) -> bytes | None:
        """None when nothing was stored under this key. Raises `StorageFailed`."""

    def write(self, key: str, content: bytes, content_type: str) -> None: ...

    def delete(self, key: str) -> None:
        """Says nothing when there is nothing to delete."""


class FileScanner(Protocol):
    def is_clean(self, content: bytes) -> bool:
        """Raises `StorageFailed` when it cannot tell. A file is never taken without an answer."""


@dataclass(frozen=True)
class FileStorage:
    store: FileStore
    scanner: FileScanner
