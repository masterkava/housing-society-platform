import hashlib
import json
import uuid
from collections.abc import Collection, Mapping
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.modules.audit.infrastructure.tables import (
    AccountAuditRecord,
    AuditRecord,
    PlatformAuditRecord,
)
from app.shared.identifiers import new_id

MASK = "***"


@dataclass(frozen=True)
class Change:
    """Old and new value of one field, as text. Mark personal data and secrets as sensitive."""

    old: str | None
    new: str | None
    sensitive: bool = False

    def as_stored(self) -> dict[str, str | None]:
        if not self.sensitive:
            return {"old": self.old, "new": self.new}
        return {
            "old": None if self.old is None else MASK,
            "new": None if self.new is None else MASK,
        }


def text_changes(
    changed: Mapping[str, tuple[object, object]], *, sensitive: Collection[str] = ()
) -> dict[str, Change]:
    """Old and new values as `app.core.records.apply` returns them."""

    def as_text(value: object) -> str | None:
        return None if value is None else str(value)

    return {
        name: Change(as_text(old), as_text(new), name in sensitive)
        for name, (old, new) in changed.items()
    }


def record_audit(
    uow: SocietyUnitOfWork,
    clock: Clock,
    *,
    action: str,
    object_type: str,
    object_id: uuid.UUID,
    changes: Mapping[str, Change] | None = None,
    reason: str | None = None,
) -> None:
    """Adds an audit record to the caller's transaction, so both commit or neither does."""
    actor = uow.context.actor
    record = AuditRecord(
        id=new_id(),
        society_id=uow.society_id,
        occurred_at=clock.now(),
        actor_kind=actor.kind,
        actor_user_id=actor.user_id,
        action=action,
        object_type=object_type,
        object_id=object_id,
        changes={name: change.as_stored() for name, change in (changes or {}).items()},
        reason=reason,
        request_id=uow.context.request_id,
    )
    record.digest = digest(record)
    uow.session.add(record)


def record_account_audit(
    session: Session,
    clock: Clock,
    *,
    user_account_id: uuid.UUID,
    action: str,
    object_type: str,
    object_id: uuid.UUID,
    request_id: str,
    changes: Mapping[str, Change] | None = None,
    reason: str | None = None,
) -> None:
    """The same for one user account, for events that belong to no society."""
    record = AccountAuditRecord(
        id=new_id(),
        user_account_id=user_account_id,
        occurred_at=clock.now(),
        actor_kind="user",
        actor_user_id=user_account_id,
        action=action,
        object_type=object_type,
        object_id=object_id,
        changes={name: change.as_stored() for name, change in (changes or {}).items()},
        reason=reason,
        request_id=request_id,
    )
    record.digest = digest(record)
    session.add(record)


def record_platform_audit(
    session: Session,
    clock: Clock,
    *,
    staff_id: uuid.UUID,
    action: str,
    object_type: str,
    object_id: uuid.UUID,
    request_id: str,
    changes: Mapping[str, Change] | None = None,
    reason: str | None = None,
) -> None:
    """The same for what our own staff do on the platform."""
    record = PlatformAuditRecord(
        id=new_id(),
        occurred_at=clock.now(),
        staff_id=staff_id,
        action=action,
        object_type=object_type,
        object_id=object_id,
        changes={name: change.as_stored() for name, change in (changes or {}).items()},
        reason=reason,
        request_id=request_id,
    )
    record.digest = digest(record)
    session.add(record)


def digest(record: AuditRecord | AccountAuditRecord | PlatformAuditRecord) -> str:
    """Lets a record be compared with its write-once copy. It covers every other column."""
    match record:
        case AuditRecord():
            who = [str(record.society_id), record.actor_kind, str(record.actor_user_id)]
        case AccountAuditRecord():
            who = [str(record.user_account_id), record.actor_kind, str(record.actor_user_id)]
        case PlatformAuditRecord():
            who = [str(record.staff_id)]
    content = [
        str(record.id),
        who,
        int(record.occurred_at.timestamp() * 1_000_000),
        record.action,
        record.object_type,
        str(record.object_id),
        record.changes,
        record.reason,
        record.request_id,
    ]
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
