from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from app.modules.property.application.register_import import KeepOldDues


@dataclass(frozen=True)
class PropertyHttp:
    """What a module above this one does with the old dues in a society's list."""

    keep_old_dues: KeepOldDues


def get_property(request: Request) -> PropertyHttp:
    found: PropertyHttp = request.app.state.property
    return found


PropertyDep = Annotated[PropertyHttp, Depends(get_property)]
