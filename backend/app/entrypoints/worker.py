"""Worker process.

    python -m app.entrypoints.worker society     role `app`, queues critical, default and bulk
    python -m app.entrypoints.worker platform    role `platform`, queue platform

The two kinds never share a process, because they hold different database credentials.
"""

import sys
from collections.abc import Sequence
from typing import Any

from celery.signals import setup_logging, worker_process_init

from app.core.clock import SystemClock
from app.core.config import load_settings
from app.core.database import Database
from app.core.events import EventProcessor, Queue
from app.core.logging import configure_logging
from app.entrypoints.composition import build_access, build_catalogue
from app.entrypoints.queue import TASK_NAME, create_celery, parse_message
from app.modules.notifications.public import AlertProvider

KINDS: dict[str, tuple[str, list[Queue]]] = {
    "society": ("app", [Queue.CRITICAL, Queue.DEFAULT, Queue.BULK]),
    "platform": ("platform", [Queue.PLATFORM]),
}


def run(kind: str, alerts: Sequence[AlertProvider] = ()) -> None:
    role, queues = KINDS[kind]
    settings = load_settings()
    configure_logging(settings.log_level)
    # Keeps Celery from replacing our logging.
    setup_logging.connect(lambda **_: None, weak=False)

    clock = SystemClock()
    database = Database(
        settings.database_url.get_secret_value(), process=f"worker-{kind}", pool_size=2
    )
    database.require_role(role)
    processor = EventProcessor(database, build_catalogue(clock, alerts), build_access(clock), clock)
    celery = create_celery(settings.redis_url.get_secret_value())

    def fresh_connections(**_: Any) -> None:
        # A database connection must not be shared between the parent and its forked children.
        database.engine.dispose(close=False)

    worker_process_init.connect(fresh_connections, weak=False)

    @celery.task(name=TASK_NAME)
    def process_event(event_id: str, event_type: str, society_id: str | None) -> None:
        processor.process(*parse_message(event_id, event_type, society_id))

    celery.worker_main(
        [
            "--quiet",
            "worker",
            "--queues",
            ",".join(queues),
            "--concurrency",
            "4" if kind == "society" else "1",
            "--without-gossip",
            "--without-mingle",
        ]
    )


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in KINDS:
        sys.exit("Usage: python -m app.entrypoints.worker society|platform")
    run(sys.argv[1])
