"""Security messages to one person. They belong to no society."""

import enum
from collections.abc import Mapping
from dataclasses import dataclass, field


class Channel(enum.StrEnum):
    SMS = "sms"
    EMAIL = "email"


# In India every SMS text must be registered on the operators' DLT platform before it can be sent.
# These texts are proposals for that registration. The adapter maps a key to its registered id.
ACCOUNT_TEMPLATES: Mapping[str, str] = {
    "sign_in_code": "{code} is your sign-in code. It is valid for 5 minutes."
    " Do not share it with anyone.",
    "contact_change_code": "{code} is your code to confirm this contact for your account."
    " It is valid for 5 minutes. Do not share it with anyone.",
    "session_reused": "We signed out one of your devices because its sign-in was used twice."
    " If this was not you, check your signed-in devices.",
    "password_changed": "The password of your account was changed."
    " If this was not you, contact your society office.",
    "contact_changed": "The phone number or email of your account was changed."
    " If this was not you, contact your society office.",
    "authenticator_added": "An authenticator app was added to your account."
    " If this was not you, contact your society office.",
    "authenticator_removed": "The authenticator app was removed from your account."
    " If this was not you, contact your society office.",
    "recovery_code_used": "A recovery code of your account was used."
    " If this was not you, contact your society office.",
}


@dataclass(frozen=True)
class AccountMessage:
    channel: Channel
    template: str
    # Kept out of every printed form: a phone number or address, and possibly a code.
    recipient: str = field(repr=False)
    values: Mapping[str, str] = field(default_factory=dict, repr=False)

    @property
    def text(self) -> str:
        return ACCOUNT_TEMPLATES[self.template].format(**self.values)
