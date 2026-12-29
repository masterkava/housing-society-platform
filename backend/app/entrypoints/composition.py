"""The one place where modules are put together. Both the API and the workers use it."""

import app.modules.audit.infrastructure.tables  # noqa: F401  # registers the tables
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
