"""Outbox relay process. Runs with the `relay` database role. Several may run at once."""

import signal
import threading

from app.core.clock import SystemClock
from app.core.config import load_settings
from app.core.database import Database
from app.core.logging import configure_logging, get_logger
from app.core.relay import BATCH_SIZE, OutboxRelay
from app.entrypoints.queue import CeleryPublisher, create_celery

DATABASE_ROLE = "relay"
IDLE_SECONDS = 1.0
ERROR_SECONDS = 5.0

log = get_logger(__name__)


def main() -> None:
    settings = load_settings()
    configure_logging(settings.log_level)
    database = Database(settings.database_url.get_secret_value(), process="relay", pool_size=1)
    database.require_role(DATABASE_ROLE)
    publisher = CeleryPublisher(create_celery(settings.redis_url.get_secret_value()))
    relay = OutboxRelay(database, publisher, SystemClock())

    stopping = threading.Event()
    for signal_number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signal_number, lambda *_: stopping.set())

    log.info("relay_started")
    while not stopping.is_set():
        try:
            if relay.run_once() < BATCH_SIZE:
                stopping.wait(IDLE_SECONDS)
        except Exception:
            log.exception("relay_failed")
            stopping.wait(ERROR_SECONDS)
    database.close()
    log.info("relay_stopped")


if __name__ == "__main__":
    main()
