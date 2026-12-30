"""Keeps uploaded files in a folder, and behaves like the storage of a cloud provider.

An address is signed, names one file, type and size, and ends after some minutes. The API process
serves these addresses, which it would not do with a real storage. The malware scan knows only the
harmless test file that every real scanner reports (https://www.eicar.org).
"""

import hashlib
import hmac
import os
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode

from fastapi import FastAPI, Request, Response

from app.core.clock import Clock, SystemClock
from app.modules.documents.public import FileStorage, Upload

# In two parts, so that a scanner does not report this file.
EICAR = rb"X5O!P%@AP[4\PZX54(P^)7CC)7}$" + b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
FAKE_KEY = b"fake-fake-fake-fake-fake-fake-files"
PATH = "/local/files"


class LocalScanner:
    def is_clean(self, content: bytes) -> bool:
        return EICAR not in content


@dataclass
class LocalFiles:
    folder: Path
    base_url: str
    clock: Clock = field(default_factory=SystemClock)

    def storage(self) -> FileStorage:
        return FileStorage(self, LocalScanner())

    def sign_upload(self, key: str, *, content_type: str, size: int, until: datetime) -> Upload:
        url = self._sign(
            "PUT", key=key, type=content_type, size=str(size), until=str(int(until.timestamp()))
        )
        return Upload(url, until, headers={"Content-Type": content_type})

    def sign_download(
        self, key: str, *, content_type: str, disposition: str, until: datetime
    ) -> str:
        end = str(int(until.timestamp()))
        return self._sign("GET", key=key, type=content_type, disposition=disposition, until=end)

    def read(self, key: str) -> bytes | None:
        path = self._path(key)
        return path.read_bytes() if path.is_file() else None

    def write(self, key: str, content: bytes, content_type: str) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def _path(self, key: str) -> Path:
        path = (self.folder / key).resolve()
        if not path.is_relative_to(self.folder.resolve()):
            raise ValueError("A key stays inside the folder")
        return path

    def _signature(self, method: str, values: dict[str, str]) -> str:
        text = urlencode(sorted({**values, "method": method}.items()))
        return hmac.new(FAKE_KEY, text.encode(), hashlib.sha256).hexdigest()

    def _sign(self, method: str, **values: str) -> str:
        query = urlencode({**values, "signature": self._signature(method, values)})
        return f"{self.base_url}{PATH}?{query}"

    def _accepted(self, request: Request) -> dict[str, str] | None:
        values = dict(request.query_params)
        given = values.pop("signature", "")
        if not hmac.compare_digest(given, self._signature(request.method, values)):
            return None
        return values if self.clock.now().timestamp() < int(values["until"]) else None

    def serve(self, app: FastAPI) -> None:
        # The storage is another site than the app, so a browser asks whether it may send there.
        allowed = {
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET, PUT",
            "Access-Control-Allow-Headers": "Content-Type",
        }

        @app.options(PATH, include_in_schema=False)
        def ask() -> Response:
            return Response(status_code=204, headers=allowed)

        @app.put(PATH, include_in_schema=False)
        async def upload(request: Request) -> Response:
            values = self._accepted(request)
            if values is None or request.headers.get("content-type") != values["type"]:
                return Response(status_code=403, headers=allowed)
            if request.headers.get("content-length") != values["size"]:
                return Response(status_code=400, headers=allowed)
            self.write(values["key"], await request.body(), values["type"])
            return Response(status_code=200, headers=allowed)

        @app.get(PATH, include_in_schema=False)
        def download(request: Request) -> Response:
            values = self._accepted(request)
            content = self.read(values["key"]) if values else None
            if values is None or content is None:
                return Response(status_code=403, headers=allowed)
            return Response(
                content,
                media_type=values["type"],
                headers={**allowed, "Content-Disposition": values["disposition"]},
            )


def local_files() -> LocalFiles:
    folder = os.environ.get("HSP_LOCAL_FILES") or Path(tempfile.gettempdir()) / "hsp-files"
    # A phone needs the address of the computer here.
    return LocalFiles(
        Path(folder), os.environ.get("HSP_LOCAL_FILES_URL", "http://localhost:8000").rstrip("/")
    )
