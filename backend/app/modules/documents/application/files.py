"""Uploading, checking and opening files. Other modules attach files through these functions."""

import hashlib
import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import quote

from sqlalchemy import func, select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid, NotFound, TooManyRequests
from app.core.logging import get_logger
from app.core.records import get_row
from app.modules.documents.application.storage import FileStorage, StorageFailed, Upload
from app.modules.documents.domain.files import (
    FILE_TYPES,
    MAX_SIZE,
    Refusal,
    looks_like,
    safe_name,
)
from app.modules.documents.infrastructure.tables import StoredFile
from app.shared.identifiers import new_id

log = get_logger(__name__)

UPLOAD = "documents.file.upload"
MANAGE = "documents.document.manage"

UPLOAD_WITHIN = timedelta(minutes=15)
OPEN_WITHIN = timedelta(minutes=5)
# Each day. The office brings the papers of many years.
UPLOADS, UPLOADS_OF_OFFICE = 40, 500


class NotUploaded(Conflict):
    code = "file.not_uploaded"
    title = "The file has not arrived yet"


class FileInUse(Conflict):
    code = "file.in_use"
    title = "This file is already attached to something"


@dataclass(frozen=True)
class NewFile:
    file_name: str
    content_type: str
    size: int


def incoming_key(society_id: uuid.UUID, file_id: uuid.UUID) -> str:
    return f"societies/{society_id}/incoming/{file_id}"


def stored_key(file: StoredFile, checksum: str | None = None) -> str:
    """With the checksum, so that what was checked can never be replaced under the same key."""
    return f"societies/{file.society_id}/files/{file.id}/{checksum or file.checksum}"


def start_upload(
    uow: SocietyUnitOfWork, clock: Clock, storage: FileStorage, new: NewFile
) -> tuple[StoredFile, Upload]:
    uow.authorise(UPLOAD)
    if new.content_type not in FILE_TYPES:
        raise _refused(Refusal.WRONG_TYPE)
    if not 0 < new.size <= MAX_SIZE:
        raise _refused(Refusal.WRONG_SIZE)
    now, person = clock.now(), uow.context.actor.user_id
    uow.lock(f"uploads:{person}")
    today = uow.session.scalar(
        select(func.count())
        .select_from(StoredFile)
        .where(
            StoredFile.society_id == uow.society_id,
            StoredFile.created_by == person,
            StoredFile.created_at > now - timedelta(days=1),
        )
    )
    if (today or 0) >= (UPLOADS_OF_OFFICE if uow.may(MANAGE) else UPLOADS):
        raise TooManyRequests(3600)
    file = StoredFile(
        id=new_id(),
        society_id=uow.society_id,
        file_name=safe_name(new.file_name, new.content_type),
        content_type=new.content_type,
        size=new.size,
        status="pending",
        created_at=now,
        created_by=person,
    )
    uow.session.add(file)
    upload = storage.store.sign_upload(
        incoming_key(uow.society_id, file.id),
        content_type=file.content_type,
        size=file.size,
        until=now + UPLOAD_WITHIN,
    )
    return file, upload


def own_file(uow: SocietyUnitOfWork, file_id: uuid.UUID, *, lock: bool = False) -> StoredFile:
    """A file that somebody else uploaded does not exist for this person."""
    uow.authorise(UPLOAD)
    file = get_row(uow, StoredFile, file_id, lock=lock)
    if file.created_by != uow.context.actor.user_id:
        raise NotFound
    return file


@dataclass(frozen=True)
class Verdict:
    checksum: str | None = None
    refusal: Refusal | None = None


def examine(storage: FileStorage, file: StoredFile) -> Verdict:
    """Outside any transaction. What passed is stored again, where no upload can reach it."""
    content = storage.store.read(incoming_key(file.society_id, file.id))
    if content is None:
        raise NotUploaded
    if len(content) != file.size:
        return Verdict(refusal=Refusal.WRONG_SIZE)
    if looks_like(content) != file.content_type:
        return Verdict(refusal=Refusal.WRONG_TYPE)
    if not storage.scanner.is_clean(content):
        return Verdict(refusal=Refusal.INFECTED)
    checksum = hashlib.sha256(content).hexdigest()
    storage.store.write(stored_key(file, checksum), content, file.content_type)
    return Verdict(checksum=checksum)


def record_verdict(
    uow: SocietyUnitOfWork, clock: Clock, file_id: uuid.UUID, verdict: Verdict
) -> StoredFile:
    file = own_file(uow, file_id, lock=True)
    # Two checks at once: the first one counts.
    if file.status == "pending":
        file.status = "refused" if verdict.refusal else "ready"
        file.refusal, file.checksum = verdict.refusal, verdict.checksum
        file.checked_at = clock.now()
        if verdict.refusal is Refusal.INFECTED:
            log.warning("infected_file_refused", file_id=file.id)
    return file


def clear_incoming(storage: FileStorage, file: StoredFile) -> None:
    try:
        storage.store.delete(incoming_key(file.society_id, file.id))
    except StorageFailed:
        # Whatever is left there is never served, and the storage deletes it after some days.
        log.warning("incoming_file_not_deleted", file_id=file.id)


def require_ready(file: StoredFile) -> StoredFile:
    if file.status == "refused":
        raise _refused(Refusal(file.refusal or Refusal.WRONG_TYPE))
    if file.status != "ready":
        raise NotUploaded
    return file


def _refused(refusal: Refusal) -> Invalid:
    return Invalid(fields=[FieldError("body.file", refusal, "This file cannot be taken")])


def use_file(uow: SocietyUnitOfWork, file_id: uuid.UUID, used_for: str) -> StoredFile:
    """Attaches a checked file that this person uploaded to one record. The caller keeps its id,
    and decides who may open it."""
    file = require_ready(own_file(uow, file_id, lock=True))
    if file.used_for is not None:
        raise FileInUse
    file.used_for = used_for
    return file


def known_files(uow: SocietyUnitOfWork, ids: Collection[uuid.UUID]) -> dict[uuid.UUID, StoredFile]:
    """For a module that shows what it attached. It has checked its own permission."""
    rows = uow.session.scalars(
        select(StoredFile).where(StoredFile.society_id == uow.society_id, StoredFile.id.in_(ids))
    )
    return {row.id: row for row in rows}


def disposition(file: StoredFile) -> str:
    how = "inline" if FILE_TYPES[file.content_type].shown else "attachment"
    plain = file.file_name.encode("ascii", "replace").decode().replace("?", "_")
    return f"{how}; filename=\"{plain}\"; filename*=UTF-8''{quote(file.file_name, safe='')}"


@dataclass(frozen=True)
class Link:
    url: str
    expires_at: datetime


def link_to(storage: FileStorage, clock: Clock, file: StoredFile) -> Link:
    """Whoever has the address can open it for some minutes, so the caller checks the reader first.
    For what must never be passed on, send the content instead."""
    until = clock.now() + OPEN_WITHIN
    url = storage.store.sign_download(
        stored_key(file), content_type=file.content_type, disposition=disposition(file), until=until
    )
    return Link(url, until)


def content_of(storage: FileStorage, file: StoredFile) -> bytes:
    """Outside any transaction."""
    content = storage.store.read(stored_key(file))
    if content is None or hashlib.sha256(content).hexdigest() != file.checksum:
        log.error("stored_file_missing_or_changed", file_id=file.id)
        raise StorageFailed
    return content
