"""The notice about personal data, and the record of what people decided."""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict
from app.modules.access.public import accounts_of, names_of
from app.modules.people.public import (
    ConsentDecision,
    ConsentPurpose,
    count_informed,
    list_consents,
    notice_seen_at,
    record_consent,
)
from app.modules.privacy.application.deletion import active_days
from app.modules.privacy.domain.notice import NOTICE_VERSION
from app.modules.privacy.domain.retention import OldKind
from app.shared.pagination import Page

READ_OWN = "privacy.own.read"
UPDATE_OWN = "privacy.own.update"
READ_CONSENTS = "privacy.consent.read"


class NoticeChanged(Conflict):
    code = "privacy.notice_changed"
    title = "The notice has changed. Read the new one"


@dataclass(frozen=True)
class Notice:
    version: int
    seen_at: datetime | None
    # Days after which something is deleted. Everything else stays.
    deleted_after: Mapping[OldKind, int]


def read_notice(uow: SocietyUnitOfWork) -> Notice:
    uow.authorise(READ_OWN)
    return Notice(NOTICE_VERSION, notice_seen_at(uow, NOTICE_VERSION), active_days(uow))


def confirm_notice(uow: SocietyUnitOfWork, clock: Clock, version: int) -> None:
    """Once for each version. A second tap changes nothing."""
    uow.authorise(UPDATE_OWN)
    if version != NOTICE_VERSION:
        raise NoticeChanged
    uow.lock(f"privacy.notice:{uow.context.actor.user_id}")
    if notice_seen_at(uow, version) is None:
        purpose, seen = ConsentPurpose.PRIVACY_NOTICE, ConsentDecision.SEEN
        record_consent(uow, clock, purpose, seen, version)


@dataclass(frozen=True)
class Decision:
    id: uuid.UUID
    name: str | None
    purpose: ConsentPurpose
    decision: ConsentDecision
    wording_version: int
    at: datetime


@dataclass(frozen=True)
class Decisions:
    page: Page[Decision]
    notice_version: int
    # Those who use the app now, and how many of them have confirmed the present notice.
    people: int
    informed: int


def list_decisions(uow: SocietyUnitOfWork, *, limit: int, cursor: str | None = None) -> Decisions:
    uow.authorise(READ_CONSENTS)
    found = list_consents(uow, limit=limit, cursor=cursor)
    names = names_of(uow, {row.user_account_id for row in found.items})
    accounts = set(accounts_of(uow).values())
    items = [
        Decision(
            row.id,
            names.get(row.user_account_id),
            ConsentPurpose(row.purpose),
            ConsentDecision(row.decision),
            row.wording_version,
            row.at,
        )
        for row in found.items
    ]
    informed = count_informed(uow, accounts, NOTICE_VERSION)
    return Decisions(Page(items, found.next_cursor), NOTICE_VERSION, len(accounts), informed)
