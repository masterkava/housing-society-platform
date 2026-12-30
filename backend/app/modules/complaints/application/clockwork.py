"""What happens because time passed. Each runs once, and does nothing if somebody was faster."""

import uuid

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.events import Received
from app.modules.complaints.application.common import (
    ConfirmationLapsed,
    DeadlinePassed,
    assignee,
    overseers,
    tell,
    write,
)
from app.modules.complaints.domain.complaints import ACTIVE, Entry, Outcome, Status
from app.modules.complaints.infrastructure.tables import Complaint


class Clockwork:
    def __init__(self, clock: Clock) -> None:
        self._clock = clock

    def escalate(self, uow: SocietyUnitOfWork, event: Received[DeadlinePassed]) -> None:
        """One level: whoever manages complaints and the chairman hear that it is late."""
        complaint = self._complaint(uow, event.payload.complaint_id)
        if (
            complaint.status not in ACTIVE
            or complaint.escalated_at is not None
            or complaint.due_at != event.payload.due_at
        ):
            return
        complaint.escalated_at = self._clock.now()
        write(uow, self._clock, complaint, Entry.ESCALATED, by_itself=True)
        people = overseers(uow, self._clock, complaint) | assignee(uow, self._clock, complaint)
        tell(uow, self._clock, complaint, "escalated", people)

    def close(self, uow: SocietyUnitOfWork, event: Received[ConfirmationLapsed]) -> None:
        """Nobody objected. The resident can still open it again for some days."""
        complaint = self._complaint(uow, event.payload.complaint_id)
        if (
            complaint.status != Status.RESOLVED
            or complaint.resolved_at != event.payload.resolved_at
        ):
            return
        complaint.status, complaint.outcome = Status.CLOSED, Outcome.DONE
        complaint.closed_at = self._clock.now()
        write(uow, self._clock, complaint, Entry.LAPSED, by_itself=True)

    def _complaint(self, uow: SocietyUnitOfWork, complaint_id: uuid.UUID) -> Complaint:
        return uow.session.scalars(
            select(Complaint)
            .where(Complaint.society_id == uow.society_id, Complaint.id == complaint_id)
            .with_for_update()
        ).one()
