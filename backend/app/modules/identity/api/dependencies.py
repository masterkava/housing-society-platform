from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from app.core.errors import Unauthenticated
from app.core.http import BearerCredentials, authenticate
from app.modules.identity.application.services import Caller, IdentityServices, SignedInUser
from app.modules.identity.application.sessions import SessionAuthenticator


@dataclass(frozen=True)
class IdentityHttp:
    """What the routes need besides the use cases."""

    services: IdentityServices
    web_origins: frozenset[str]


def get_identity(request: Request) -> IdentityHttp:
    identity: IdentityHttp = request.app.state.identity
    return identity


def get_services(request: Request) -> IdentityServices:
    return get_identity(request).services


def get_caller(request: Request) -> Caller:
    # Behind a load balancer this is the real address only if uvicorn trusts that balancer.
    address = request.client.host if request.client else "unknown"
    return Caller(address=address, request_id=request.state.request_id)


ServicesDep = Annotated[IdentityServices, Depends(get_services)]
CallerDep = Annotated[Caller, Depends(get_caller)]


def get_signed_in_user(
    request: Request, credentials: BearerCredentials, services: ServicesDep, caller: CallerDep
) -> SignedInUser:
    principal = authenticate(request, credentials)
    authenticator = SessionAuthenticator(services.tokens, services.clock)
    with services.database.transaction() as session:
        if not authenticator.is_session_active(session, principal):
            raise Unauthenticated
    return SignedInUser(principal, caller)


UserDep = Annotated[SignedInUser, Depends(get_signed_in_user)]
