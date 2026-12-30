from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from app.modules.billing.application.opening import AfterOpening


@dataclass(frozen=True)
class BillingHttp:
    """What modules above this one do when the old balances are posted."""

    after_opening: Sequence[AfterOpening] = ()


def get_billing(request: Request) -> BillingHttp:
    billing: BillingHttp = request.app.state.billing
    return billing


BillingDep = Annotated[BillingHttp, Depends(get_billing)]
