import uuid

from sqlalchemy import select

from app.core.database import Database
from app.modules.audit.application.record_audit import digest
from app.modules.audit.infrastructure.tables import AuditRecord
from app.modules.audit.public import Change, record_audit
from tests.conftest import FakeAccess, FakeClock, context_for


def test_the_digest_can_be_recomputed_from_the_stored_row_and_reveals_changes(
    app_db: Database, clock: FakeClock, society_a: uuid.UUID
) -> None:
    with app_db.society_transaction(context_for(society_a), FakeAccess()) as uow:
        record_audit(
            uow,
            clock,
            action="unit.renamed",
            object_type="unit",
            object_id=uuid.uuid7(),
            changes={"label": Change("A-1", "अ-१")},
            reason="Correction",
        )
    with app_db.society_transaction(context_for(society_a), FakeAccess()) as uow:
        stored = uow.session.scalars(select(AuditRecord)).one()
        uow.session.expunge(stored)
    assert digest(stored) == stored.digest
    stored.reason = "Something else"
    assert digest(stored) != stored.digest
