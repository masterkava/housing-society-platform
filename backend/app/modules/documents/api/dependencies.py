from typing import Annotated

from fastapi import Depends, Request

from app.modules.documents.application.storage import FileStorage, StorageFailed


def get_files(request: Request) -> FileStorage:
    files: FileStorage | None = request.app.state.files
    if files is None:
        raise StorageFailed
    return files


FilesDep = Annotated[FileStorage, Depends(get_files)]
