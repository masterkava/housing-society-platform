from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from app.modules.access.application.invitations import Joined
from app.modules.access.application.policy import AccessControl
from app.modules.identity.public import ContactVault


@dataclass(frozen=True)
class AccessHttp:
    control: AccessControl
    vault: ContactVault
    joined: Joined


def get_access(request: Request) -> AccessHttp:
    access: AccessHttp = request.app.state.access
    return access


AccessDep = Annotated[AccessHttp, Depends(get_access)]


def get_vault(access: AccessDep) -> ContactVault:
    return access.vault


VaultDep = Annotated[ContactVault, Depends(get_vault)]
