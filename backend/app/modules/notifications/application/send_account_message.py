import uuid
from collections.abc import Mapping, Sequence
from typing import Protocol

from app.core.clock import Clock
from app.core.database import Database
from app.core.logging import get_logger
from app.modules.notifications.domain.messages import AccountMessage, Channel
from app.modules.notifications.infrastructure.tables import AccountDelivery
from app.shared.identifiers import new_id

log = get_logger(__name__)

TRIES_PER_PROVIDER = 2


class SendFailed(Exception):
    """Raised by an adapter. `temporary` says whether the same provider may be tried again."""

    def __init__(self, reason: str, *, temporary: bool) -> None:
        super().__init__(reason)
        self.temporary = temporary


class MessageProvider(Protocol):
    """Port for an SMS or email provider. An adapter sets its own short timeout."""

    name: str

    def send(self, message: AccountMessage) -> str:
        """Returns the provider's message id, or raises `SendFailed`."""


class AccountMessenger:
    """Sends security messages at once, while the person waits (ADR-031).

    Call it outside a transaction. Without a configured provider every message fails.
    """

    def __init__(
        self,
        database: Database,
        providers: Mapping[Channel, Sequence[MessageProvider]],
        clock: Clock,
    ) -> None:
        self._database = database
        self._providers = providers
        self._clock = clock

    def send(self, message: AccountMessage, user_account_id: uuid.UUID | None) -> bool:
        delivery_id = new_id()
        with self._database.transaction() as session:
            session.add(
                AccountDelivery(
                    id=delivery_id,
                    user_account_id=user_account_id,
                    channel=message.channel.value,
                    template=message.template,
                    status="pending",
                    created_at=self._clock.now(),
                )
            )
        sent = self._try_providers(message)
        with self._database.transaction() as session:
            delivery = session.get_one(AccountDelivery, delivery_id)
            delivery.status = "sent" if sent else "failed"
            delivery.finished_at = self._clock.now()
            if sent:
                delivery.provider, delivery.provider_message_id = sent
        if not sent:
            log.error("account_message_failed", channel=message.channel, template=message.template)
        return sent is not None

    def _try_providers(self, message: AccountMessage) -> tuple[str, str] | None:
        for provider in self._providers.get(message.channel, ()):
            for _ in range(TRIES_PER_PROVIDER):
                try:
                    return provider.name, provider.send(message)
                except SendFailed as failure:
                    log.warning("provider_failed", provider=provider.name, reason=str(failure))
                    if not failure.temporary:
                        break
        return None
