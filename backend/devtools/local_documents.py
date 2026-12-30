"""Puts invented papers into one local society, as an administrator would."""

import uuid
from datetime import date

from sqlalchemy import select

from app.core.clock import Clock
from app.core.context import Actor, SocietyContext
from app.core.database import Database
from app.entrypoints.composition import build_access
from app.modules.documents.application.documents import DocumentDetails, add_document, add_version
from app.modules.documents.application.files import (
    NewFile,
    examine,
    incoming_key,
    record_verdict,
    start_upload,
)
from app.modules.documents.domain.documents import DocumentAudience, DocumentCategory
from app.modules.documents.infrastructure.tables import Document
from app.modules.society.infrastructure.tables import Unit
from devtools.local_files import LocalFiles

A, C = DocumentAudience, DocumentCategory
# Title, kind, readers, date, flat, and what is written in it.
PAPERS: list[tuple[str, DocumentCategory, DocumentAudience, date | None, str | None, list[str]]] = [
    ("Share certificate, A-101", C.FLAT_PAPER, A.FLAT_OWNERS, date(2019, 6, 1), "A-101",
     ["Certificate number 1", "Ten shares of fifty rupees each"]),
    ("Fire safety inspection", C.REPORT, A.COMMITTEE, date(2026, 8, 20), None,
     ["Two extinguishers in Tower A are due for refilling."]),
    ("Request for a no-objection certificate", C.FORM, A.EVERYONE, None, None,
     ["Flat:", "Name of the owner:", "What the certificate is for:"]),
    ("Audit report 2025-26", C.REPORT, A.OWNERS, date(2026, 7, 31), None,
     ["Report of the auditor to the members"]),
    ("Water supply on Sundays", C.CIRCULAR, A.EVERYONE, date(2026, 11, 5), None,
     ["The tanks are cleaned on the first Sunday of each month.",
      "There is no water between 10 in the morning and 2 in the afternoon."]),
    ("Minutes of the annual general meeting", C.MINUTES, A.OWNERS, date(2026, 9, 27), None,
     ["Present: 21 members", "1. The accounts of 2025-26 were adopted.",
      "2. The painting of the outside walls was approved."]),
    ("Bye-laws of the society", C.BYE_LAWS, A.EVERYONE, date(2026, 9, 27), None,
     ["1. Name of the society", "2. Area of operation", "3. Objects", "4. Membership"]),
]  # fmt: skip


def keep_example_documents(
    society_side: Database, clock: Clock, files: LocalFiles, society_id: uuid.UUID, user: uuid.UUID
) -> None:
    """Does nothing if there are documents already."""
    storage, access = files.storage(), build_access(clock)
    context = SocietyContext(society_id, Actor(user), "local-seed")
    with society_side.society_transaction(context, access) as uow:
        if uow.session.scalar(select(Document.id).limit(1)):
            return
        flats = {row.label: row.id for row in uow.session.scalars(select(Unit))}

        def upload(title: str, lines: list[str]) -> uuid.UUID:
            content = small_pdf(title, lines)
            new = NewFile(f"{title}.pdf", "application/pdf", len(content))
            file, _ = start_upload(uow, clock, storage, new)
            uow.session.flush()
            files.write(incoming_key(society_id, file.id), content, file.content_type)
            record_verdict(uow, clock, file.id, examine(storage, file))
            uow.session.flush()
            files.delete(incoming_key(society_id, file.id))
            return file.id

        for title, category, audience, day, flat, lines in PAPERS:
            if flat and flat not in flats:
                continue
            found = add_document(
                uow,
                clock,
                DocumentDetails(title, category, audience, day, None),
                unit_id=flats[flat] if flat else None,
                file_id=upload(title, lines),
            )
        change = "Rule 4 as amended by the general meeting"
        newer = upload(title, [*lines, "5. Parking"])
        add_version(uow, clock, found.row.document.id, 1, newer, change)


def small_pdf(title: str, lines: list[str]) -> bytes:
    """One page of plain text."""

    def text(value: str) -> str:
        return value.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")

    written = "".join(f"0 -26 Td ({text(line)}) Tj " for line in ["Green Park (invented)", *lines])
    page = f"BT /F1 22 Tf 60 760 Td ({text(title)}) Tj /F1 13 Tf {written}ET".encode()
    parts = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R"
        b" /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(page), page),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    content, places = b"%PDF-1.4\n", []
    for number, part in enumerate(parts, 1):
        places.append(len(content))
        content += b"%d 0 obj\n%s\nendobj\n" % (number, part)
    table = b"".join(b"%010d 00000 n \n" % place for place in places)
    return content + (
        b"xref\n0 6\n0000000000 65535 f \n%strailer\n<< /Size 6 /Root 1 0 R >>\n"
        b"startxref\n%d\n%%%%EOF\n" % (table, len(content))
    )
