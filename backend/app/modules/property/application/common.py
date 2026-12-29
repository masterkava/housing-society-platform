"""What the use cases of the register share."""

import uuid
from collections.abc import Collection, Mapping

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, PermissionDenied
from app.modules.audit.public import Change, record_audit
from app.modules.people.public import all_ids_of, my_party_ids, require_parties
from app.modules.platform.public import SocietyStatus, read_status

READ_REGISTER = "property.register.read"
UPDATE_REGISTER = "property.register.update"


class OwnRecord(PermissionDenied):
    code = "property.own_record"
    title = "Somebody else must record this, because it is about you"


class LaterRecord(Conflict):
    code = "property.later_record"
    title = "There is a later entry already. Correct that one instead"


def check_parties(uow: SocietyUnitOfWork, ids: Collection[uuid.UUID]) -> None:
    """They must be in the register. Nobody writes their own rights, except while the society is
    being set up and one administrator enters everything."""
    require_parties(uow, ids)
    refuse_own(uow, ids)


def refuse_own(uow: SocietyUnitOfWork, ids: Collection[uuid.UUID]) -> None:
    """The second half of `check_parties`."""
    mine = set(my_party_ids(uow))
    if not mine & all_ids_of(uow.session, uow.society_id, ids):
        return
    if read_status(uow.session, uow.society_id) is not SocietyStatus.ONBOARDING:
        raise OwnRecord


def audit(
    uow: SocietyUnitOfWork,
    clock: Clock,
    what: str,
    unit_id: uuid.UUID,
    changes: Mapping[str, str | None] | None = None,
    reason: str | None = None,
) -> None:
    """Everything in this register is about a flat, so that is what the log names."""
    record_audit(
        uow,
        clock,
        action=f"property.{what}",
        object_type="society.unit",
        object_id=unit_id,
        changes={name: Change(None, value) for name, value in (changes or {}).items()},
        reason=reason,
    )
