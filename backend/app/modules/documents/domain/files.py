"""Which files are taken, and how to tell that one is what it says it is."""

import enum
import io
import re
import zipfile
from dataclasses import dataclass

MEGABYTE = 1024 * 1024
MAX_SIZE = 20 * MEGABYTE


class Refusal(enum.StrEnum):
    WRONG_SIZE = "file_size"
    WRONG_TYPE = "file_type"
    INFECTED = "file_infected"


@dataclass(frozen=True)
class FileType:
    content_type: str
    extensions: tuple[str, ...]
    # A browser can show it. Everything else is saved, never opened in the page.
    shown: bool


_OFFICE = "application/vnd.openxmlformats-officedocument"
FILE_TYPES = {
    one.content_type: one
    for one in (
        FileType("application/pdf", (".pdf",), shown=True),
        FileType("image/jpeg", (".jpg", ".jpeg"), shown=True),
        FileType("image/png", (".png",), shown=True),
        FileType(f"{_OFFICE}.wordprocessingml.document", (".docx",), shown=False),
        FileType(f"{_OFFICE}.spreadsheetml.sheet", (".xlsx",), shown=False),
    )
}
# The main part of each kind of Office file.
_OFFICE_PARTS = {"word/document.xml": ".docx", "xl/workbook.xml": ".xlsx"}


def looks_like(content: bytes) -> str | None:
    """The content type by what is inside. The name and the sender's word count for nothing."""
    if b"%PDF-" in content[:1024]:
        return "application/pdf"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content.startswith(b"PK\x03\x04"):
        return _office_type(content)
    return None


def _office_type(content: bytes) -> str | None:
    """Reads the list of parts only. Nothing is unpacked, and a file with macros is not taken."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            parts = set(archive.namelist())
    except zipfile.BadZipFile, ValueError, NotImplementedError:
        return None
    if any(part.lower().endswith("vbaproject.bin") for part in parts):
        return None
    found = [ending for part, ending in _OFFICE_PARTS.items() if part in parts]
    if len(found) != 1:
        return None
    return next(one.content_type for one in FILE_TYPES.values() if found[0] in one.extensions)


_NOT_IN_A_NAME = re.compile(r'[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069"<>|:*?]')


def safe_name(name: str, content_type: str) -> str:
    """Without folders and hidden characters, and with an ending that fits the content."""
    last = re.split(r"[\\/]", name)[-1]
    clean = " ".join(_NOT_IN_A_NAME.sub("", last).split()).lstrip(".")
    endings = FILE_TYPES[content_type].extensions
    stem = clean
    ending = next((one for one in endings if clean.lower().endswith(one)), None)
    if ending:
        stem = clean[: -len(ending)]
    return f"{stem[:100].strip() or 'file'}{ending or endings[0]}"
