"""The one place where modules are put together. Both the API and the workers use it."""

# Each of these registers its tables.
import app.modules.audit.infrastructure.tables
import app.modules.identity.infrastructure.tables
import app.modules.notifications.infrastructure.tables
import app.modules.platform.infrastructure.tables  # noqa: F401
from app.core.clock import Clock
from app.core.events import EventCatalogue
from app.core.jobs import JobRunner
from app.modules.system.public import system_check_job


def build_catalogue(clock: Clock) -> EventCatalogue:
    catalogue = EventCatalogue()
    jobs = JobRunner(clock)
    jobs.add(system_check_job)
    jobs.register(catalogue)
    return catalogue
