from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class FieldError:
    field: str
    code: str
    message: str


class DomainError(Exception):
    """An expected refusal with a stable code. The HTTP layer maps each subclass to a status."""

    code = "domain.error"
    title = "The request could not be completed"

    def __init__(
        self,
        detail: str | None = None,
        *,
        code: str | None = None,
        fields: Sequence[FieldError] = (),
    ) -> None:
        super().__init__(detail or self.title)
        self.detail = detail
        self.code = code or type(self).code
        self.fields = tuple(fields)


class Unauthenticated(DomainError):
    code = "auth.not_signed_in"
    title = "Sign in to continue"


class StepUpNeeded(Unauthenticated):
    code = "auth.step_up_needed"
    title = "Confirm that it is you to continue"


class PermissionDenied(DomainError):
    code = "access.denied"
    title = "You are not allowed to do this"


class NotFound(DomainError):
    code = "resource.not_found"
    title = "Not found"


class Conflict(DomainError):
    code = "resource.conflict"
    title = "The record has changed or is not in the right state"


class Invalid(DomainError):
    code = "request.invalid"
    title = "Some of the information is not valid"


class TooManyRequests(DomainError):
    code = "request.too_many"
    title = "Too many attempts. Try again later"

    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__()
        self.retry_after_seconds = max(1, retry_after_seconds)


class Unavailable(DomainError):
    code = "service.unavailable"
    title = "The service is temporarily unavailable"
