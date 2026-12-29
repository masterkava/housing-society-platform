import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class Actor:
    """Who caused an action. No user id means the system itself, for example a scheduled job."""

    user_id: uuid.UUID | None
    # Known only while the person's own request runs, not later in a job.
    session_id: uuid.UUID | None = None

    @property
    def is_system(self) -> bool:
        return self.user_id is None

    @property
    def kind(self) -> str:
        return "system" if self.is_system else "user"


SYSTEM = Actor(user_id=None)


@dataclass(frozen=True)
class SocietyContext:
    """The verified society of a transaction.

    Build it only after a membership check, or from an event the server wrote itself.
    Never build it from a value the client sent.
    """

    society_id: uuid.UUID
    actor: Actor
    request_id: str


@dataclass(frozen=True)
class PlatformContext:
    """Context for work that belongs to no society."""

    actor: Actor
    request_id: str
