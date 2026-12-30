"""Keeps messages in memory instead of sending them, so that local sign-in works."""

from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI

from app.modules.notifications.public import AccountMessage, Channel, PhoneAlert, SendFailed


@dataclass
class LocalMailbox:
    """An SMS and email provider that sends nothing."""

    name: str = "local"
    messages: list[AccountMessage] = field(default_factory=list)
    failures: list[SendFailed] = field(default_factory=list)

    def send(self, message: AccountMessage) -> str:
        if self.failures:
            raise self.failures.pop(0)
        self.messages.append(message)
        del self.messages[:-100]
        return f"local-{len(self.messages)}"

    def providers(self) -> dict[Channel, list[LocalMailbox]]:
        return {channel: [self] for channel in Channel}


@dataclass
class LocalPhones:
    """A push service that rings no phone."""

    name: str = "local"
    alerts: list[PhoneAlert] = field(default_factory=list)
    failures: list[SendFailed] = field(default_factory=list)

    def send(self, alert: PhoneAlert) -> str:
        if self.failures:
            raise self.failures.pop(0)
        self.alerts.append(alert)
        return f"local-{len(self.alerts)}"


def show_messages(app: FastAPI, mailbox: LocalMailbox) -> None:
    @app.get("/local/messages", include_in_schema=False)
    def messages() -> list[dict[str, Any]]:
        """Newest first."""
        return [
            {"recipient": message.recipient, "template": message.template, "text": message.text}
            for message in reversed(mailbox.messages)
        ]
