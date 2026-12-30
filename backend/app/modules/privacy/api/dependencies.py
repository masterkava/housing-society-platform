from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from app.modules.privacy.application.deletion import Offers


@dataclass(frozen=True)
class PrivacyHttp:
    # What each module knows about its old records.
    old: Offers


def _old(request: Request) -> Offers:
    services: PrivacyHttp = request.app.state.privacy
    return services.old


OldDep = Annotated[Offers, Depends(_old)]
