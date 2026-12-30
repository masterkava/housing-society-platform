"""The register of maintenance contracts, and the reminder before each one ends."""

import uuid
from collections.abc import Collection, Sequence
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from sqlalchemy import ColumnElement, and_, exists, or_, select, tuple_
from sqlalchemy.orm import aliased

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid, NotFound
from app.core.events import EventPayload, Received, SocietyEvent, publish
from app.core.paging import key_from_cursor
from app.core.records import apply, created, get_row, touch
from app.modules.access.public import RoleKey, appointed_users, roles_with
from app.modules.assets.domain.contracts import ContractKind, ContractState, Term, state_on
from app.modules.assets.infrastructure.tables import MaintenanceContract
from app.modules.audit.public import record_audit, text_changes
from app.modules.committee.public import office_holders
from app.modules.documents.public import StoredFile, known_files, use_file
from app.modules.expenses.public import VendorName, vendor_names
from app.modules.notifications.public import NewMessage, tell_members
from app.shared.dates import india_date
from app.shared.pagination import Page, encode_key_cursor

READ = "assets.contract.read"
MANAGE = "assets.contract.manage"
SOURCE = "assets.maintenance_contract"

type ContractShow = Literal["current", "past"]


class ContractNotOpen(Conflict):
    code = "assets.contract_not_open"
    title = "This contract was closed"


class AlreadyRenewed(Conflict):
    code = "assets.already_renewed"
    title = "This contract was renewed already"


class ContractEnding(EventPayload):
    contract_id: uuid.UUID
    ends_on: date


# Held back until the morning of the reminder.
CONTRACT_ENDING = SocietyEvent("assets.contract_ending.v1", ContractEnding)


@dataclass(frozen=True)
class ContractDetails:
    kind: ContractKind
    covers: str
    starts_on: date
    ends_on: date
    vendor_id: uuid.UUID | None = None
    company: str | None = None
    amount: Decimal | None = None
    note: str | None = None
    file_id: uuid.UUID | None = None


@dataclass(frozen=True)
class ContractShown:
    contract: MaintenanceContract
    state: ContractState
    company_name: str
    remind_on: date
    renewed_by: uuid.UUID | None
    file: StoredFile | None


# Reading


def list_contracts(
    uow: SocietyUnitOfWork,
    clock: Clock,
    *,
    show: ContractShow,
    limit: int,
    cursor: str | None = None,
) -> Page[ContractShown]:
    """Current ones by their last day, so what needs attention comes first. Past ones from the
    latest back."""
    uow.authorise(READ)
    row, today = MaintenanceContract, india_date(clock.now())
    # A lapsed contract stays current until it is renewed or closed. Nobody shall overlook it.
    past = or_(row.closed_at.is_not(None), and_(row.ends_on < today, _is_renewed()))
    key = tuple_(row.ends_on, row.id)
    query = select(row).where(row.society_id == uow.society_id)
    if show == "current":
        query = query.where(~past).order_by(row.ends_on, row.id)
    else:
        query = query.where(past).order_by(row.ends_on.desc(), row.id.desc())
    if cursor is not None:
        after = _place(cursor)
        query = query.where(key > after if show == "current" else key < after)
    found = uow.session.scalars(query.limit(limit + 1)).all()
    following = None
    if len(found) > limit:
        last = found[limit - 1]
        following = encode_key_cursor(last.ends_on.isoformat(), last.id)
    return Page(_show(uow, clock, found[:limit]), following)


def _is_renewed() -> ColumnElement[bool]:
    later = aliased(MaintenanceContract)
    return exists().where(
        later.society_id == MaintenanceContract.society_id,
        later.renews_id == MaintenanceContract.id,
        later.closed_at.is_(None),
    )


def _place(cursor: str) -> tuple[date, uuid.UUID]:
    day, last = key_from_cursor(cursor)
    try:
        return date.fromisoformat(day), last
    except ValueError as error:
        raise Invalid(
            fields=[FieldError("query.cursor", "cursor_invalid", "Unknown cursor")]
        ) from error


def read_contract(uow: SocietyUnitOfWork, clock: Clock, contract_id: uuid.UUID) -> ContractShown:
    uow.authorise(READ)
    return _one(uow, clock, get_row(uow, MaintenanceContract, contract_id))


def file_of(uow: SocietyUnitOfWork, contract_id: uuid.UUID) -> StoredFile:
    uow.authorise(READ)
    row = get_row(uow, MaintenanceContract, contract_id)
    if row.file_id is None:
        raise NotFound
    return known_files(uow, [row.file_id])[row.file_id]


def vendor_choices(uow: SocietyUnitOfWork) -> list[VendorName]:
    """Names only. Whoever keeps contracts need not see what vendors are owed."""
    uow.authorise(MANAGE)
    return [one for one in vendor_names(uow) if one.active]


def _renewals(uow: SocietyUnitOfWork, ids: Collection[uuid.UUID]) -> dict[uuid.UUID, uuid.UUID]:
    rows = uow.session.execute(
        select(MaintenanceContract.renews_id, MaintenanceContract.id).where(
            MaintenanceContract.society_id == uow.society_id,
            MaintenanceContract.renews_id.in_(ids),
            MaintenanceContract.closed_at.is_(None),
        )
    )
    return {before: after for before, after in rows if before is not None}


def _show(
    uow: SocietyUnitOfWork, clock: Clock, rows: Sequence[MaintenanceContract]
) -> list[ContractShown]:
    today = india_date(clock.now())
    renewals = _renewals(uow, [row.id for row in rows])
    vendors = (
        {one.id: one.name for one in vendor_names(uow)}
        if any(row.vendor_id for row in rows)
        else {}
    )
    files = known_files(uow, [row.file_id for row in rows if row.file_id])

    def shown(row: MaintenanceContract) -> ContractShown:
        term, renewed_by = _term(row), renewals.get(row.id)
        closed = row.closed_at is not None
        return ContractShown(
            row,
            state_on(today, term, closed=closed, renewed=renewed_by is not None),
            vendors[row.vendor_id] if row.vendor_id else row.company or "",
            term.remind_on,
            renewed_by,
            files[row.file_id] if row.file_id else None,
        )

    return [shown(row) for row in rows]


def _one(uow: SocietyUnitOfWork, clock: Clock, row: MaintenanceContract) -> ContractShown:
    return _show(uow, clock, [row])[0]


def _term(row: MaintenanceContract) -> Term:
    return Term(row.starts_on, row.ends_on)


# Keeping the register


def add_contract(uow: SocietyUnitOfWork, clock: Clock, new: ContractDetails) -> ContractShown:
    uow.authorise(MANAGE)
    return _add(uow, clock, new, None)


def renew_contract(
    uow: SocietyUnitOfWork, clock: Clock, contract_id: uuid.UUID, new: ContractDetails
) -> ContractShown:
    """The next term, also with another company. The contract before it stays as it was."""
    uow.authorise(MANAGE)
    before = _open(uow, contract_id)
    if _renewals(uow, [before.id]):
        raise AlreadyRenewed
    if new.starts_on <= before.starts_on or new.ends_on <= before.ends_on:
        field = "starts_on" if new.starts_on <= before.starts_on else "ends_on"
        raise Invalid(
            fields=[FieldError(f"body.{field}", "before_last_term", "Choose a later day")]
        )
    return _add(uow, clock, new, before.id)


def _add(
    uow: SocietyUnitOfWork, clock: Clock, new: ContractDetails, renews: uuid.UUID | None
) -> ContractShown:
    values = _checked(uow, new, None)
    row = MaintenanceContract(**created(uow, clock), **values, renews_id=renews)
    uow.session.add(row)
    if new.file_id is not None:
        use_file(uow, new.file_id, SOURCE)
    uow.session.flush()
    _watch(uow, clock, row)
    record_audit(
        uow,
        clock,
        action="assets.contract.renewed" if renews else "assets.contract.added",
        object_type=SOURCE,
        object_id=row.id,
        changes=text_changes({name: (None, value) for name, value in values.items()}),
    )
    return _saved(uow, clock, row)


def change_contract(
    uow: SocietyUnitOfWork,
    clock: Clock,
    contract_id: uuid.UUID,
    based_on: int,
    new: ContractDetails,
) -> ContractShown:
    uow.authorise(MANAGE)
    row = _open(uow, contract_id)
    values = _checked(uow, new, row.vendor_id)
    if new.file_id is not None and new.file_id != row.file_id:
        use_file(uow, new.file_id, SOURCE)
    touch(uow, clock, row, based_on)
    changed = apply(row, values)
    uow.session.flush()
    if "ends_on" in changed:
        _watch(uow, clock, row)
    record_audit(
        uow,
        clock,
        action="assets.contract.changed",
        object_type=SOURCE,
        object_id=row.id,
        changes=text_changes(changed),
    )
    return _saved(uow, clock, row)


def close_contract(
    uow: SocietyUnitOfWork, clock: Clock, contract_id: uuid.UUID, reason: str
) -> ContractShown:
    """It is not renewed, was ended early, or was entered by mistake. Nobody is reminded of it."""
    uow.authorise(MANAGE)
    row = _open(uow, contract_id)
    if _renewals(uow, [row.id]):
        raise AlreadyRenewed
    touch(uow, clock, row, row.version)
    row.closed_at, row.closed_by = clock.now(), uow.context.actor.user_id
    row.close_reason = reason
    uow.session.flush()
    record_audit(
        uow,
        clock,
        action="assets.contract.closed",
        object_type=SOURCE,
        object_id=row.id,
        reason=reason,
    )
    if row.renews_id is not None:
        # The one before it is without a renewal again, and its reminder may have been skipped.
        _watch(uow, clock, get_row(uow, MaintenanceContract, row.renews_id, lock=True))
    return _saved(uow, clock, row)


def _open(uow: SocietyUnitOfWork, contract_id: uuid.UUID) -> MaintenanceContract:
    row = get_row(uow, MaintenanceContract, contract_id, lock=True)
    if row.closed_at is not None:
        raise ContractNotOpen
    return row


def _saved(uow: SocietyUnitOfWork, clock: Clock, row: MaintenanceContract) -> ContractShown:
    """Amounts are read back with two decimals, as the database keeps them."""
    uow.session.flush()
    uow.session.refresh(row)
    return _one(uow, clock, row)


def _checked(
    uow: SocietyUnitOfWork, new: ContractDetails, vendor_before: uuid.UUID | None
) -> dict[str, object]:
    problems = []
    if new.ends_on < new.starts_on:
        problems.append(FieldError("body.ends_on", "before_start", "Choose a later day"))
    if (new.vendor_id is None) == (new.company is None):
        problems.append(FieldError("body.company", "choose_company", "Say which company it is"))
    elif new.vendor_id not in (None, vendor_before) and new.vendor_id not in {
        one.id for one in vendor_names(uow) if one.active
    }:
        problems.append(FieldError("body.vendor_id", "unknown_vendor", "Choose a vendor"))
    if problems:
        raise Invalid(fields=problems)
    return asdict(new)


# The reminder


def _watch(uow: SocietyUnitOfWork, clock: Clock, row: MaintenanceContract) -> None:
    """If the day of the reminder has passed already, people are told at once. Nobody is reminded
    of a contract that was over when it was written down."""
    if row.reminded_for == row.ends_on or row.ends_on < india_date(clock.now()):
        return
    payload = ContractEnding(contract_id=row.id, ends_on=row.ends_on)
    publish(uow, CONTRACT_ENDING, payload, clock, not_before=_term(row).remind_at)


class ContractReminder:
    """Consumes `assets.contract_ending.v1`."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock

    def handle(self, uow: SocietyUnitOfWork, event: Received[ContractEnding]) -> None:
        row = get_row(uow, MaintenanceContract, event.payload.contract_id, lock=True)
        if (
            row.closed_at is not None
            or row.ends_on != event.payload.ends_on
            or row.reminded_for == row.ends_on
            or _renewals(uow, [row.id])
        ):
            return
        row.reminded_for = row.ends_on
        shown = _one(uow, self._clock, row)
        tell_members(
            uow,
            self._clock,
            NewMessage(
                "assets.contract_ending",
                {
                    "covers": row.covers,
                    "company": shown.company_name,
                    "day": f"{row.ends_on.day} {row.ends_on:%B %Y}",
                },
                SOURCE,
                row.id,
            ),
            # Whoever arranges the next one, and the two who decide and pay.
            appointed_users(uow, self._clock, MANAGE)
            | office_holders(
                uow, self._clock, roles_with(MANAGE) | {RoleKey.CHAIRMAN, RoleKey.TREASURER}
            ),
        )
