"""Small files of each kind, and how a client uploads one."""

import io
import zipfile
from typing import Any

from fastapi.testclient import TestClient

PDF = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF"
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 20
JPEG = b"\xff\xd8\xff\xe0" + b"\0" * 20
TYPES = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def office(*parts: str) -> bytes:
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w") as archive:
        for part in ("[Content_Types].xml", *parts):
            archive.writestr(part, "<x/>")
    return held.getvalue()


def send_file(
    client: TestClient,
    base: str,
    content: bytes,
    name: str = "paper.pdf",
    *,
    headers: dict[str, str] | None = None,
    check: bool = True,
) -> Any:
    """The three steps of a client. Returns the id of the file."""
    kind = TYPES[name.rsplit(".", 1)[-1]]
    body = {"file_name": name, "content_type": kind, "size": len(content)}
    started = client.post(f"{base}/files", json=body, headers=headers)
    assert started.status_code == 201, started.text
    upload = started.json()
    sent = client.request(
        upload["method"], upload["url"], content=content, headers=upload["headers"]
    )
    assert sent.status_code == 200, sent.text
    if check:
        checked = client.post(f"{base}/files/{upload['file_id']}/check", headers=headers)
        assert checked.json()["status"] == "ready", checked.text
    return upload["file_id"]
