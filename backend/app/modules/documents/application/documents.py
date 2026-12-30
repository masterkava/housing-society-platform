"""The society's papers: who keeps them, and who may read which."""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import ColumnElement, Select, and_, false, or_, select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid, NotFound
from app.core.fields import contains
from app.core.paging import id_from_cursor
from app.core.records import apply, created, get_row, touch
from app.modules.access.public import names_of
from app.modules.audit.public import Change, record_audit, text_changes
from app.modules.documents.application.files import MANAGE, use_file
from app.modules.documents.domain.documents import (
    ABOUT_A_FLAT,
    RESTRICTED,
    DocumentAudience,
    DocumentCategory,
)
from app.modules.documents.infrastructure.tables import Document, DocumentVersion, StoredFile
from app.modules.property.public import (
    current_occupancy,
    current_ownership,
    my_occupancies,
    my_tenures,
)
from app.modules.society.public import current_unit, known_units
from app.shared.identifiers import new_id
from app.shared.pagination import Page, encode_cursor

READ = "documents.document.read"
READ_FLATS = "documents.flat.read"
READ_OWN = "documents.own.read"

OBJECT = "documents.document"


class Withdrawn(Conflict):
    code = "document.withdrawn"
    title = "This document was withdrawn"


class NoLink(Conflict):
    code = "document.no_link"
    title = "This document has no address of its own. Ask for its content"


@dataclass(frozen=True)
class DocumentDetails:
    title: str
    category: DocumentCategory
    audience: DocumentAudience
    dated_on: date | None
    note: str | None


@dataclass(frozen=True)
class DocumentRow:
    document: Document
    version: DocumentVersion
    file: StoredFile
    unit_label: str | None

    @property
    def restricted(self) -> bool:
        return self.document.audience in RESTRICTED


@dataclass(frozen=True)
class DocumentDetail:
    row: DocumentRow
    versions: Sequence[tuple[DocumentVersion, StoredFile]]
    names: Mapping[uuid.UUID, str] = field(default_factory=dict)


# Keeping them


def add_document(
    uow: SocietyUnitOfWork,
    clock: Clock,
    details: DocumentDetails,
    *,
    unit_id: uuid.UUID | None,
    file_id: uuid.UUID,
) -> DocumentDetail:
    uow.authorise(MANAGE)
    _require_fitting(details, about_flat=unit_id is not None)
    document = Document(
        **created(uow, clock),
        title=details.title,
        category=details.category,
        audience=details.audience,
        dated_on=details.dated_on,
        note=details.note,
        unit_id=unit_id,
        latest=1,
    )
    if unit_id is not None:
        current_unit(uow, unit_id)
        _name_readers(uow, clock, document, unit_id)
    uow.session.add(document)
    uow.session.flush()
    _add_version(uow, clock, document, file_id, None)
    record_audit(
        uow,
        clock,
        action="documents.document.added",
        object_type=OBJECT,
        object_id=document.id,
        changes=text_changes(
            {
                "title": (None, document.title),
                "category": (None, document.category),
                "audience": (None, document.audience),
            },
            sensitive=_sensitive(document),
        ),
    )
    return _detail(uow, document)


def _name_readers(
    uow: SocietyUnitOfWork, clock: Clock, document: Document, unit_id: uuid.UUID
) -> None:
    ownership = current_ownership(uow, clock, unit_id)
    document.tenure_id = ownership.tenure_id if ownership else None
    if document.audience == DocumentAudience.FLAT_OWNERS and ownership is None:
        raise Invalid(fields=[FieldError("body.unit_id", "no_owner", "The flat has no owner")])
    if document.audience == DocumentAudience.FLAT_HOME:
        document.occupancy_id = current_occupancy(uow, clock, unit_id)
        if document.occupancy_id is None:
            message = "Nobody lives in the flat"
            raise Invalid(fields=[FieldError("body.unit_id", "nobody_lives_there", message)])


def _require_fitting(details: DocumentDetails, *, about_flat: bool) -> None:
    if (details.category is DocumentCategory.FLAT_PAPER) != about_flat:
        code = "flat_needed" if details.category is DocumentCategory.FLAT_PAPER else "no_flat_here"
        raise Invalid(fields=[FieldError("body.unit_id", code, "Only papers of a flat have one")])
    if (details.audience in ABOUT_A_FLAT) != about_flat:
        message = "Choose who may read it"
        raise Invalid(fields=[FieldError("body.audience", "audience_unfit", message)])


def _sensitive(document: Document) -> Sequence[str]:
    """The papers of a flat often carry a person's name in their title."""
    return ("title", "note") if document.unit_id else ("note",)


def _add_version(
    uow: SocietyUnitOfWork, clock: Clock, document: Document, file_id: uuid.UUID, change: str | None
) -> None:
    file = use_file(uow, file_id, "documents.version")
    uow.session.add(
        DocumentVersion(
            id=new_id(),
            society_id=uow.society_id,
            document_id=document.id,
            number=document.latest,
            file_id=file.id,
            change=change,
            created_at=clock.now(),
            created_by=uow.context.actor.user_id,
        )
    )
    uow.session.flush()


def _to_change(uow: SocietyUnitOfWork, document_id: uuid.UUID) -> Document:
    uow.authorise(MANAGE)
    document = get_row(uow, Document, document_id, lock=True)
    if not _office_reads(uow, document):
        raise NotFound
    if document.withdrawn_at is not None:
        raise Withdrawn
    return document


def change_document(
    uow: SocietyUnitOfWork,
    clock: Clock,
    document_id: uuid.UUID,
    based_on: int,
    details: DocumentDetails,
) -> DocumentDetail:
    document = _to_change(uow, document_id)
    _require_fitting(details, about_flat=document.unit_id is not None)
    if document.unit_id and details.audience != document.audience:
        # The people were found when it was added. Others may live there now.
        message = "Withdraw it and add it again for other readers"
        raise Invalid(fields=[FieldError("body.audience", "audience_fixed", message)])
    touch(uow, clock, document, based_on)
    changed = apply(document, vars(details))
    record_audit(
        uow,
        clock,
        action="documents.document.changed",
        object_type=OBJECT,
        object_id=document.id,
        changes=text_changes(changed, sensitive=_sensitive(document)),
    )
    uow.session.flush()
    return _detail(uow, document)


def add_version(
    uow: SocietyUnitOfWork,
    clock: Clock,
    document_id: uuid.UUID,
    based_on: int,
    file_id: uuid.UUID,
    change: str | None,
) -> DocumentDetail:
    document = _to_change(uow, document_id)
    touch(uow, clock, document, based_on)
    document.latest += 1
    _add_version(uow, clock, document, file_id, change)
    record_audit(
        uow,
        clock,
        action="documents.document.version_added",
        object_type=OBJECT,
        object_id=document.id,
        changes={"version": Change(str(document.latest - 1), str(document.latest))},
        reason=change,
    )
    return _detail(uow, document)


def withdraw_document(
    uow: SocietyUnitOfWork, clock: Clock, document_id: uuid.UUID, reason: str
) -> DocumentDetail:
    """It leaves everybody's list and stays with the office. Nothing is deleted."""
    document = _to_change(uow, document_id)
    touch(uow, clock, document, document.version)
    document.withdrawn_at, document.withdrawn_reason = clock.now(), reason
    record_audit(
        uow,
        clock,
        action="documents.document.withdrawn",
        object_type=OBJECT,
        object_id=document.id,
        reason=reason,
    )
    uow.session.flush()
    return _detail(uow, document)


# Reading them


@dataclass(frozen=True)
class DocumentFilter:
    category: DocumentCategory | None = None
    unit_id: uuid.UUID | None = None
    search: str | None = None
    include_withdrawn: bool = False


def list_documents(
    uow: SocietyUnitOfWork, chosen: DocumentFilter, *, limit: int, cursor: str | None = None
) -> Page[DocumentRow]:
    """For the office, newest first."""
    uow.authorise(READ)
    conditions: list[ColumnElement[bool]] = []
    if not uow.may(READ_FLATS):
        conditions.append(Document.unit_id.is_(None))
    if chosen.unit_id is not None:
        conditions.append(Document.unit_id == chosen.unit_id)
    if not chosen.include_withdrawn:
        conditions.append(Document.withdrawn_at.is_(None))
    return _page(uow, chosen, conditions, limit, cursor)


def list_my_documents(
    uow: SocietyUnitOfWork,
    clock: Clock,
    chosen: DocumentFilter,
    *,
    limit: int,
    cursor: str | None = None,
) -> Page[DocumentRow]:
    """What this person may read as a resident, or as a member of the committee."""
    uow.authorise(READ_OWN)
    return _page(uow, chosen, [_for_me(uow, clock)], limit, cursor)


def _for_me(uow: SocietyUnitOfWork, clock: Clock) -> ColumnElement[bool]:
    tenures = my_tenures(uow, clock, READ_FLATS)
    homes = my_occupancies(uow, clock, READ_FLATS)
    audiences = [DocumentAudience.EVERYONE]
    if tenures:
        audiences.append(DocumentAudience.OWNERS)
    if uow.may(READ):
        audiences += [DocumentAudience.OWNERS, DocumentAudience.COMMITTEE]
    return and_(
        Document.withdrawn_at.is_(None),
        or_(
            Document.audience.in_(audiences),
            Document.tenure_id.in_(tenures) if tenures else false(),
            Document.occupancy_id.in_(homes) if homes else false(),
        ),
    )


def _page(
    uow: SocietyUnitOfWork,
    chosen: DocumentFilter,
    conditions: Sequence[ColumnElement[bool]],
    limit: int,
    cursor: str | None,
) -> Page[DocumentRow]:
    query = _latest(uow).where(*conditions)
    if chosen.category is not None:
        query = query.where(Document.category == chosen.category)
    if chosen.search:
        query = query.where(Document.title.ilike(contains(chosen.search)))
    if cursor is not None:
        query = query.where(Document.id < id_from_cursor(cursor))
    found = uow.session.execute(query.order_by(Document.id.desc()).limit(limit + 1)).all()
    rows = _named(uow, [(row[0], row[1], row[2]) for row in found[:limit]])
    return Page(rows, encode_cursor(rows[-1].document.id) if len(found) > limit else None)


def _latest(uow: SocietyUnitOfWork) -> Select[Document, DocumentVersion, StoredFile]:
    return (
        select(Document, DocumentVersion, StoredFile)
        .join(
            DocumentVersion,
            (DocumentVersion.society_id == Document.society_id)
            & (DocumentVersion.document_id == Document.id)
            & (DocumentVersion.number == Document.latest),
        )
        .join(
            StoredFile,
            (StoredFile.society_id == DocumentVersion.society_id)
            & (StoredFile.id == DocumentVersion.file_id),
        )
        .where(Document.society_id == uow.society_id)
    )


def _named(
    uow: SocietyUnitOfWork, found: Sequence[tuple[Document, DocumentVersion, StoredFile]]
) -> list[DocumentRow]:
    units = known_units(uow, {document.unit_id for document, _, _ in found if document.unit_id})
    return [
        DocumentRow(*one, units[one[0].unit_id].label if one[0].unit_id else None) for one in found
    ]


def read_document(uow: SocietyUnitOfWork, document_id: uuid.UUID) -> DocumentDetail:
    """For the office, with every version."""
    uow.authorise(READ)
    document = get_row(uow, Document, document_id)
    if not _office_reads(uow, document):
        raise NotFound
    return _detail(uow, document)


def _office_reads(uow: SocietyUnitOfWork, document: Document) -> bool:
    return uow.may(READ) and (document.unit_id is None or uow.may(READ_FLATS))


def _versions(
    uow: SocietyUnitOfWork, document: Document
) -> Sequence[tuple[DocumentVersion, StoredFile]]:
    rows = uow.session.execute(
        select(DocumentVersion, StoredFile)
        .join(
            StoredFile,
            (StoredFile.society_id == DocumentVersion.society_id)
            & (StoredFile.id == DocumentVersion.file_id),
        )
        .where(
            DocumentVersion.society_id == uow.society_id,
            DocumentVersion.document_id == document.id,
        )
        .order_by(DocumentVersion.number.desc())
    )
    return [(row[0], row[1]) for row in rows]


def _detail(uow: SocietyUnitOfWork, document: Document) -> DocumentDetail:
    versions = _versions(uow, document)
    (row,) = _named(uow, [(document, *versions[0])])
    return DocumentDetail(
        row, versions, names_of(uow, {version.created_by for version, _ in versions})
    )


@dataclass(frozen=True)
class ToOpen:
    file: StoredFile
    restricted: bool


def open_document(
    uow: SocietyUnitOfWork, clock: Clock, document_id: uuid.UUID, number: int | None = None
) -> ToOpen:
    """The file, once it is clear that this person may read it now. Only the office opens older
    versions and what was withdrawn."""
    uow.authorise(READ_OWN)
    document = get_row(uow, Document, document_id)
    if not _office_reads(uow, document):
        mine = select(Document.id).where(Document.id == document.id, _for_me(uow, clock))
        if number not in (None, document.latest) or uow.session.scalar(mine) is None:
            raise NotFound
    wanted = number or document.latest
    file = next((file for one, file in _versions(uow, document) if one.number == wanted), None)
    if file is None:
        raise NotFound
    restricted = document.audience in RESTRICTED
    if restricted:
        record_audit(
            uow,
            clock,
            action="documents.document.opened",
            object_type=OBJECT,
            object_id=document.id,
            changes={"version": Change(None, str(wanted))},
        )
    return ToOpen(file, restricted)
