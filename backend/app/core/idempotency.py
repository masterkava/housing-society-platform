"""Makes a repeated command return its first result instead of acting twice."""

import hashlib
import json
from collections.abc import Callable
from datetime import timedelta

from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import DomainError
from app.core.tables import IdempotencyKey
from app.shared.identifiers import new_id

KEPT_FOR = timedelta(hours=24)


class IdempotencyKeyReused(DomainError):
    code = "idempotency.key_reused"
    title = "This idempotency key was already used for a different request"


def fingerprint(*parts: object) -> str:
    canonical = json.dumps(parts, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def run_once[R: BaseModel](
    uow: SocietyUnitOfWork,
    *,
    key: str,
    request_fingerprint: str,
    response_model: type[R],
    command: Callable[[], R],
    clock: Clock,
) -> R:
    """The key, the change and the stored response commit together, or not at all.

    A simultaneous repeat waits on the unique key until the first request has committed.
    """
    actor_id = uow.context.actor.user_id
    if actor_id is None:
        raise ValueError("Only a user's command can carry an idempotency key")
    now = clock.now()
    fresh = {
        "request_fingerprint": request_fingerprint,
        "response": None,
        "created_at": now,
        "expires_at": now + KEPT_FOR,
    }
    claimed = uow.session.scalar(
        insert(IdempotencyKey)
        .values(id=new_id(), society_id=uow.society_id, actor_user_id=actor_id, key=key, **fresh)
        .on_conflict_do_update(
            index_elements=["society_id", "actor_user_id", "key"],
            set_=fresh,
            where=IdempotencyKey.expires_at <= now,
        )
        .returning(IdempotencyKey.id)
    )
    mine = (
        IdempotencyKey.society_id == uow.society_id,
        IdempotencyKey.actor_user_id == actor_id,
        IdempotencyKey.key == key,
    )
    if claimed is None:
        first = uow.session.execute(
            select(IdempotencyKey.request_fingerprint, IdempotencyKey.response).where(*mine)
        ).one()
        if first.request_fingerprint != request_fingerprint:
            raise IdempotencyKeyReused
        return response_model.model_validate(first.response)
    response = command()
    uow.session.execute(
        update(IdempotencyKey).where(*mine).values(response=response.model_dump(mode="json"))
    )
    return response
