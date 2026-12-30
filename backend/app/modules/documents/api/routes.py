"""Files for every module, and the documents of the society."""

import uuid
from typing import Annotated, Any

from fastapi import Query, Response

from app.core.database import SocietyUnitOfWork
from app.core.events import EnterSociety
from app.core.fields import Cursor, Limit, Search
from app.core.http import (
    ClockDep,
    in_society,
    in_society_steps,
    problem_responses,
    society_router,
)
from app.modules.documents.api.dependencies import FilesDep
from app.modules.documents.api.schemas import (
    DocumentChange,
    DocumentFields,
    DocumentList,
    DocumentReason,
    DocumentSummary,
    FileInput,
    FileView,
    LinkView,
    NewDocument,
    NewVersion,
    SocietyDocumentView,
    UploadView,
    VersionView,
    WhichVersion,
)
from app.modules.documents.application.documents import (
    READ,
    READ_OWN,
    DocumentDetail,
    DocumentDetails,
    DocumentFilter,
    DocumentRow,
    NoLink,
    add_document,
    add_version,
    change_document,
    list_documents,
    list_my_documents,
    open_document,
    read_document,
    withdraw_document,
)
from app.modules.documents.application.files import (
    MANAGE,
    UPLOAD,
    NewFile,
    clear_incoming,
    content_of,
    disposition,
    examine,
    link_to,
    own_file,
    record_verdict,
    require_ready,
    start_upload,
)
from app.modules.documents.domain.documents import DocumentCategory
from app.shared.pagination import DEFAULT_PAGE_SIZE, Page

router = society_router("documents")
CONFLICT = problem_responses(409)


def _details(body: DocumentFields) -> DocumentDetails:
    return DocumentDetails(body.title, body.category, body.audience, body.dated_on, body.note)


def _summary(row: DocumentRow) -> dict[str, Any]:
    document, file = row.document, row.file
    return {
        "id": document.id,
        "title": document.title,
        "category": document.category,
        "audience": document.audience,
        "dated_on": document.dated_on,
        "note": document.note,
        "unit_id": document.unit_id,
        "unit_label": row.unit_label,
        "file_name": file.file_name,
        "content_type": file.content_type,
        "size": file.size,
        "number": document.latest,
        "added_at": row.version.created_at,
        "restricted": row.restricted,
        "withdrawn_at": document.withdrawn_at,
    }


def _list(page: Page[DocumentRow]) -> DocumentList:
    return DocumentList(
        items=[DocumentSummary(**_summary(row)) for row in page.items], next_cursor=page.next_cursor
    )


def _view(found: DocumentDetail) -> SocietyDocumentView:
    document = found.row.document
    return SocietyDocumentView(
        **_summary(found.row),
        version=document.version,
        withdrawn_reason=document.withdrawn_reason,
        versions=[
            VersionView(
                number=version.number,
                file_name=file.file_name,
                content_type=file.content_type,
                size=file.size,
                change=version.change,
                added_at=version.created_at,
                added_by=found.names.get(version.created_by) if version.created_by else None,
            )
            for version, file in found.versions
        ],
    )


# Files


@router.post(
    "/files",
    status_code=201,
    operation_id="startUpload",
    summary="Say which file is coming, and get an address to send it to",
    responses=problem_responses(429),
)
def post_file(
    uow: Annotated[SocietyUnitOfWork, in_society(UPLOAD)],
    clock: ClockDep,
    files: FilesDep,
    body: FileInput,
) -> UploadView:
    new = NewFile(body.file_name, body.content_type, body.size)
    file, upload = start_upload(uow, clock, files, new)
    return UploadView(
        file_id=file.id,
        url=upload.url,
        method="PUT",
        headers=dict(upload.headers),
        expires_at=upload.expires_at,
    )


@router.post(
    "/files/{file_id}/check",
    operation_id="finishUpload",
    summary="Have a file checked once it was sent. Only then can something use it",
    responses=CONFLICT,
)
def post_check(
    steps: Annotated[EnterSociety, in_society_steps(UPLOAD)],
    clock: ClockDep,
    files: FilesDep,
    file_id: uuid.UUID,
) -> FileView:
    with steps() as uow:
        file = own_file(uow, file_id)
    if file.status == "pending":
        verdict = examine(files, file)
        with steps() as uow:
            file = record_verdict(uow, clock, file_id, verdict)
        clear_incoming(files, file)
    return FileView.model_validate(require_ready(file), from_attributes=True)


# Documents, for the office


@router.get("/documents", operation_id="listDocuments", summary="For the office, newest first")
def get_documents(
    uow: Annotated[SocietyUnitOfWork, in_society(READ)],
    category: DocumentCategory | None = None,
    unit_id: uuid.UUID | None = None,
    q: Search = None,
    include_withdrawn: bool = False,
    limit: Limit = DEFAULT_PAGE_SIZE,
    cursor: Cursor = None,
) -> DocumentList:
    chosen = DocumentFilter(category, unit_id, q, include_withdrawn)
    return _list(list_documents(uow, chosen, limit=limit, cursor=cursor))


@router.post(
    "/documents",
    status_code=201,
    operation_id="createDocument",
    summary="Add a document whose file was uploaded and checked",
    responses=CONFLICT,
)
def post_document(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE)], clock: ClockDep, body: NewDocument
) -> SocietyDocumentView:
    return _view(
        add_document(uow, clock, _details(body), unit_id=body.unit_id, file_id=body.file_id)
    )


@router.get("/documents/{document_id}", operation_id="getDocument", summary="With all its versions")
def get_document(
    uow: Annotated[SocietyUnitOfWork, in_society(READ)], document_id: uuid.UUID
) -> SocietyDocumentView:
    return _view(read_document(uow, document_id))


@router.put(
    "/documents/{document_id}",
    operation_id="updateDocument",
    summary="Change what is said about it, or who may read it",
    responses=CONFLICT,
)
def put_document(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE)],
    clock: ClockDep,
    document_id: uuid.UUID,
    body: DocumentChange,
) -> SocietyDocumentView:
    return _view(change_document(uow, clock, document_id, body.version, _details(body)))


@router.post(
    "/documents/{document_id}/versions",
    status_code=201,
    operation_id="addDocumentVersion",
    summary="Put a newer file in place of the last one, which is kept",
    responses=CONFLICT,
)
def post_version(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE)],
    clock: ClockDep,
    document_id: uuid.UUID,
    body: NewVersion,
) -> SocietyDocumentView:
    return _view(add_version(uow, clock, document_id, body.version, body.file_id, body.change))


@router.post(
    "/documents/{document_id}/withdraw",
    operation_id="withdrawDocument",
    summary="Take it out of everybody's list",
    responses=CONFLICT,
)
def post_withdraw(
    uow: Annotated[SocietyUnitOfWork, in_society(MANAGE)],
    clock: ClockDep,
    document_id: uuid.UUID,
    body: DocumentReason,
) -> SocietyDocumentView:
    return _view(withdraw_document(uow, clock, document_id, body.reason))


# Documents, for whoever may read them


@router.get(
    "/my-documents", operation_id="listMyDocuments", summary="All that you may read, newest first"
)
def get_own_documents(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_OWN)],
    clock: ClockDep,
    category: DocumentCategory | None = None,
    q: Search = None,
    limit: Limit = DEFAULT_PAGE_SIZE,
    cursor: Cursor = None,
) -> DocumentList:
    chosen = DocumentFilter(category, search=q)
    return _list(list_my_documents(uow, clock, chosen, limit=limit, cursor=cursor))


@router.post(
    "/documents/{document_id}/link",
    operation_id="createDocumentLink",
    summary="An address that opens the file for some minutes. A restricted document has none",
    responses=CONFLICT,
)
def post_link(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_OWN)],
    clock: ClockDep,
    files: FilesDep,
    document_id: uuid.UUID,
    body: WhichVersion,
) -> LinkView:
    found = open_document(uow, clock, document_id, body.number)
    if found.restricted:
        raise NoLink
    return LinkView.model_validate(link_to(files, clock, found.file), from_attributes=True)


@router.get(
    "/documents/{document_id}/content",
    operation_id="getDocumentContent",
    summary="The file itself. It works only for whoever is signed in and may read it",
    response_class=Response,
    responses={
        200: {
            "description": "The file",
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    },
)
def get_content(
    steps: Annotated[EnterSociety, in_society_steps(READ_OWN)],
    clock: ClockDep,
    files: FilesDep,
    document_id: uuid.UUID,
    number: Annotated[int | None, Query(ge=1)] = None,
) -> Response:
    with steps() as uow:
        file = open_document(uow, clock, document_id, number).file
    return Response(
        content_of(files, file),
        media_type=file.content_type,
        headers={
            "Content-Disposition": disposition(file),
            "Content-Security-Policy": "sandbox; default-src 'none'",
        },
    )
