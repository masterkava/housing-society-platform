import uuid
from datetime import datetime
from typing import Annotated

from pydantic import Field, SecretStr, StringConstraints

from app.core.errors import FieldError, Invalid
from app.core.http import ApiModel
from app.modules.identity.domain.contact import Contact, ContactKind, NotAContact
from app.modules.identity.domain.rules import (
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
    ClientKind,
)

Code = Annotated[str, StringConstraints(pattern=r"^[0-9]{6}$")]
DeviceLabel = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


def parse_contact(kind: ContactKind, value: str, field: str) -> Contact:
    try:
        return Contact.parse(kind, value)
    except NotAContact as error:
        raise Invalid(fields=[FieldError(field, f"{kind}_invalid", str(error))]) from error


class ContactInput(ApiModel):
    kind: ContactKind
    value: str = Field(max_length=254, repr=False)

    def parsed(self) -> Contact:
        return parse_contact(self.kind, self.value, "body.value")


class SentCodeView(ApiModel):
    challenge_id: uuid.UUID
    expires_at: datetime
    resend_after_seconds: int


class CodeSignIn(ApiModel):
    challenge_id: uuid.UUID
    code: Code = Field(repr=False)
    client: ClientKind
    device_label: DeviceLabel | None = None


class PasswordSignIn(ApiModel):
    email: str = Field(max_length=254, repr=False)
    password: SecretStr = Field(max_length=PASSWORD_MAX_LENGTH)
    client: ClientKind
    device_label: DeviceLabel | None = None


class RefreshInput(ApiModel):
    """The mobile app sends its token. A browser sends an empty object and its cookie."""

    refresh_token: SecretStr | None = Field(default=None, max_length=200)


class SignedInView(ApiModel):
    user_id: uuid.UUID
    session_id: uuid.UUID
    access_token: str = Field(repr=False)
    access_token_expires_in: int
    refresh_token: str | None = Field(
        repr=False, description="Empty for a browser, which gets it as a cookie it cannot read"
    )


class ProfileView(ApiModel):
    id: uuid.UUID
    phone: str | None = Field(repr=False)
    email: str | None = Field(repr=False)
    has_password: bool
    has_authenticator: bool


class SessionView(ApiModel):
    id: uuid.UUID
    client: ClientKind
    device_label: str | None
    created_at: datetime
    last_used_at: datetime
    is_current: bool


class SessionList(ApiModel):
    items: list[SessionView]


class ConfirmContact(ApiModel):
    challenge_id: uuid.UUID
    code: Code = Field(repr=False)


class NewPassword(ApiModel):
    password: SecretStr = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)


class NewAuthenticatorView(ApiModel):
    secret: str = Field(repr=False)
    uri: str = Field(repr=False, description="Shown as a QR code for the authenticator app")


class AuthenticatorCode(ApiModel):
    code: Code = Field(repr=False)


class RecoveryCodes(ApiModel):
    recovery_codes: list[str] = Field(repr=False, description="Shown once. Each works once")


class StepUp(ApiModel):
    code: str = Field(
        min_length=6, max_length=20, repr=False, description="An authenticator or recovery code"
    )
