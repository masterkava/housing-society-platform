"""Celery as transport. The outbox owns durability and retries, so Celery's own are off."""

import uuid

from celery import Celery

from app.core.relay import DispatchMessage

TASK_NAME = "core.process_event"


def create_celery(redis_url: str) -> Celery:
    celery = Celery("hsp", broker=redis_url)
    celery.conf.update(
        task_serializer="json",
        accept_content=["json"],
        task_ignore_result=True,
        task_default_queue="default",
        task_publish_retry=False,
        # One message at a time, so that a long task does not hold others back.
        worker_prefetch_multiplier=1,
        worker_hijack_root_logger=False,
        worker_redirect_stdouts=False,
        broker_connection_retry_on_startup=True,
        broker_transport_options={"socket_connect_timeout": 5, "socket_timeout": 5},
        timezone="UTC",
    )
    return celery


class CeleryPublisher:
    def __init__(self, celery: Celery) -> None:
        self._celery = celery

    def send(self, message: DispatchMessage) -> None:
        self._celery.send_task(
            TASK_NAME,
            kwargs={
                "event_id": str(message.event_id),
                "event_type": message.event_type,
                "society_id": str(message.society_id) if message.society_id else None,
            },
            queue=message.queue,
            retry=False,
        )


def parse_message(
    event_id: str, event_type: str, society_id: str | None
) -> tuple[uuid.UUID, str, uuid.UUID | None]:
    return uuid.UUID(event_id), event_type, uuid.UUID(society_id) if society_id else None
