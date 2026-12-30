"""Public interface of the documents module."""

from app.modules.documents.api.dependencies import FilesDep
from app.modules.documents.application.files import (
    FileInUse,
    Link,
    content_of,
    disposition,
    known_files,
    link_to,
    use_file,
)
from app.modules.documents.application.storage import (
    FileScanner,
    FileStorage,
    FileStore,
    StorageFailed,
    Upload,
)
from app.modules.documents.infrastructure.tables import StoredFile

__all__ = [
    "FileInUse",
    "FileScanner",
    "FileStorage",
    "FileStore",
    "FilesDep",
    "Link",
    "StorageFailed",
    "StoredFile",
    "Upload",
    "content_of",
    "disposition",
    "known_files",
    "link_to",
    "use_file",
]
