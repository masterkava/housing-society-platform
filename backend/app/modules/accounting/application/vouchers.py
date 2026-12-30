"""Entries that people write. One person prepares a voucher, and another posts it."""

import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid, PermissionDenied
from app.core.paging import id_from_cursor
from app.core.records import created, get_row, touch
from app.modules.accounting.application.common import (
    POST,
    PREPARE,
    READ_JOURNAL,
    REVERSE,
    Books,
    audit,
    sub_ledger_of,
    year_of,
)
from app.modules.accounting.application.posting import (
    IN_ADJUSTMENT_PERIOD,
    Posting,
    find_period,
    lines_of,
    post,
)
from app.modules.accounting.domain.charts import SystemKey
from app.modules.accounting.domain.ledger import (
    OF_ONE_YEAR,
    EntryType,
    Line,
    PeriodStatus,
    SubLedgerKind,
    Treatment,
    settle_between_funds,
    swapped,
    totals,
)
from app.modules.accounting.infrastructure.tables import (
    Investment,
    JournalEntry,
    Period,
    Voucher,
)
from app.modules.identity.public import require_recent_second_factor
from app.modules.people.public import known_party_ids
from app.modules.society.public import present_nodes
from app.shared.pagination import Page, encode_cursor

SOURCE = "accounting.voucher"
# What people may write themselves.
WRITTEN = frozenset({EntryType.ORDINARY, EntryType.AUDIT_ADJUSTMENT, EntryType.APPROPRIATION})
# Each rupee on these belongs to a bill, a payment or an opening balance.
OF_VENDORS = frozenset(
    {SystemKey.VENDOR_PAYABLES, SystemKey.VENDOR_ADVANCES, SystemKey.RETENTION_PAYABLE}
)


class VoucherNotOpen(Conflict):
    code = "accounting.voucher_not_open"
    title = "This voucher is no longer in a state that allows this"


class SecondPersonNeeded(PermissionDenied):
    code = "accounting.second_person_needed"
    title = "Somebody other than the person who prepared it must decide"


class NotReversible(Conflict):
    code = "accounting.not_reversible"
    title = "This entry cannot be reversed here"


class AlreadyReversed(Conflict):
    code = "accounting.already_reversed"
    title = "This entry was reversed already, or somebody has prepared it"


@dataclass(frozen=True)
class VoucherDetails:
    entry_type: EntryType
    entry_date: date
    narration: str
    reference: str | None
    reason: str | None
    lines: Sequence[Line]


@dataclass(frozen=True)
class Examined:
    """What a voucher would do if it were posted now."""

    # As they would be posted, with what one fund then owes another.
    lines: Sequence[Line]
    debit: Decimal
    credit: Decimal
    problems: Sequence[FieldError]


# Checking


def examine(uow: SocietyUnitOfWork, new: VoucherDetails) -> Examined:
    uow.authorise(READ_JOURNAL)
    return _examine(uow, Books(uow), new)


def _examine(uow: SocietyUnitOfWork, books: Books, new: VoucherDetails) -> Examined:
    problems = _heading_problems(uow, new)
    # A reversal repeats lines that were right when they were posted.
    if new.entry_type is not EntryType.REVERSAL:
        problems += line_problems(uow, books, new.lines)
        problems += _use_problems(books, new)
    debit, credit = totals(new.lines)
    lines = list(new.lines)
    if len(lines) < 2 or debit == 0:
        problems.append(FieldError("body.lines", "two_lines", "Enter at least two lines"))
    elif debit != credit:
        problems.append(FieldError("body.lines", "not_balanced", "Debits and credits differ"))
    else:
        lines = settle_between_funds(lines, books.system[SystemKey.INTER_FUND].id)
    return Examined(lines, debit, credit, problems)


def _heading_problems(uow: SocietyUnitOfWork, new: VoucherDetails) -> list[FieldError]:
    problems = []
    adjustment = new.entry_type in IN_ADJUSTMENT_PERIOD
    if adjustment:
        year = year_of(uow, new.entry_date)
        if year is not None and year.ends_on != new.entry_date:
            problems.append(
                FieldError("body.entry_date", "last_day_of_year", "Choose the last day of the year")
            )
    period = find_period(uow, new.entry_date, adjustment=adjustment)
    if period is None or period.status not in (PeriodStatus.OPEN, PeriodStatus.SOFT_CLOSED):
        problems.append(FieldError("body.entry_date", "period_not_open", "This month is not open"))
    elif period.status == PeriodStatus.SOFT_CLOSED and not new.reason:
        problems.append(FieldError("body.reason", "reason_needed", "Say why it comes late"))
    if new.entry_type is EntryType.APPROPRIATION and not new.reference:
        problems.append(FieldError("body.reference", "resolution_needed", "Name the resolution"))
    return problems


def line_problems(
    uow: SocietyUnitOfWork, books: Books, lines: Sequence[Line], path: str = "body.lines"
) -> list[FieldError]:
    """Whether every line names things that exist and fit together."""
    named = defaultdict(set)
    for line in lines:
        if line.sub_ledger:
            named[line.sub_ledger.kind].add(line.sub_ledger.id)
    parties = known_party_ids(uow, named[SubLedgerKind.PARTY])
    deposits = {
        row.id: row
        for row in uow.session.scalars(
            select(Investment).where(
                Investment.society_id == uow.society_id,
                Investment.id.in_(named[SubLedgerKind.INVESTMENT]),
            )
        )
    }
    nodes = {node.id for node in present_nodes(uow)}
    problems: list[FieldError] = []
    for number, line in enumerate(lines):

        def add(name: str, code: str, message: str, number: int = number) -> None:
            problems.append(FieldError(f"{path}.{number}.{name}", code, message))

        if (line.debit > 0) == (line.credit > 0):
            add("debit", "one_side", "Enter either a debit or a credit")
        account, fund = books.accounts.get(line.account_id), books.funds.get(line.fund_id)
        if fund is None or not fund.active:
            add("fund_id", "unknown_fund", "Choose a fund")
        if account is None or account.heading or not account.active:
            add("account_id", "unknown_account", "Choose an account")
            continue
        owner = books.fund_of_balance.get(account.id)
        if owner is not None and owner.id != line.fund_id:
            add("fund_id", "other_fund", f"This account belongs to {owner.name}")
        if account.control != (line.sub_ledger.kind if line.sub_ledger else None):
            add("sub_ledger_id", f"needs_{account.control or 'nothing'}", "Say who or what")
        elif line.sub_ledger and line.sub_ledger.kind is SubLedgerKind.PARTY:
            if line.sub_ledger.id not in parties:
                add("sub_ledger_id", "needs_party", "Choose a person or organisation")
        elif line.sub_ledger and line.sub_ledger.kind is SubLedgerKind.INVESTMENT:
            deposit = deposits.get(line.sub_ledger.id)
            if deposit is None or deposit.account_id != account.id:
                add("sub_ledger_id", "needs_investment", "Choose a deposit")
            elif deposit.fund_id != line.fund_id:
                add("fund_id", "deposit_of_other_fund", "This deposit belongs to another fund")
        if line.cost_centre_id and line.cost_centre_id not in nodes:
            add("cost_centre_id", "unknown_building", "Choose a building")
    return problems


def _use_problems(books: Books, new: VoucherDetails) -> list[FieldError]:
    """Accounts that people may not write to, and how the society shows its funds."""
    problems = []
    for number, line in enumerate(new.lines):
        account, fund = books.accounts.get(line.account_id), books.funds.get(line.fund_id)
        if account is None or fund is None:
            continue
        field = f"body.lines.{number}.account_id"
        if account.system_key == SystemKey.INTER_FUND:
            problems.append(FieldError(field, "added_by_program", "The program adds these lines"))
        elif account.control == SubLedgerKind.RECEIVABLE_ACCOUNT:
            problems.append(
                FieldError(field, "from_bills_only", "Bills and receipts change what members owe")
            )
        elif account.system_key in OF_VENDORS:
            problems.append(
                FieldError(field, "from_expenses_only", "Bills of vendors and payments change this")
            )
        elif new.entry_type is not EntryType.ORDINARY:
            continue
        elif account.type in OF_ONE_YEAR and fund.treatment == Treatment.DIRECT:
            problems.append(
                FieldError(field, "fund_is_direct", "Use the balance account of this fund")
            )
        elif account.id == fund.balance_account_id and fund.treatment != Treatment.DIRECT:
            problems.append(
                FieldError(field, "fund_through_statement", "Use an income or expense account")
            )
    return problems


# Preparing


def save_voucher(
    uow: SocietyUnitOfWork,
    clock: Clock,
    new: VoucherDetails,
    voucher_id: uuid.UUID | None = None,
    based_on: int = 0,
) -> Voucher:
    """A draft may still be wrong. Handing it in is refused until it is right."""
    uow.authorise(PREPARE)
    Books(uow)
    if new.entry_type not in WRITTEN:
        raise Invalid(fields=[FieldError("body.entry_type", "not_offered", "Choose another type")])
    values = {
        "entry_type": new.entry_type,
        "entry_date": new.entry_date,
        "narration": new.narration,
        "reference": new.reference,
        "reason": new.reason,
        "lines": [store_line(line) for line in new.lines],
    }
    if voucher_id is None:
        row = Voucher(**created(uow, clock), status="draft", **values)
        uow.session.add(row)
        uow.session.flush()
        _audit(uow, clock, "prepared", row)
        return row
    row = _open_voucher(uow, voucher_id, "draft")
    if row.entry_type == EntryType.REVERSAL:
        raise VoucherNotOpen
    touch(uow, clock, row, based_on)
    for name, value in values.items():
        setattr(row, name, value)
    uow.session.flush()
    _audit(uow, clock, "changed", row)
    return row


def submit_voucher(uow: SocietyUnitOfWork, clock: Clock, voucher_id: uuid.UUID) -> Voucher:
    uow.authorise(PREPARE)
    row = _open_voucher(uow, voucher_id, "draft")
    _require_right(uow, row)
    row.status = "submitted"
    row.submitted_at, row.submitted_by = clock.now(), uow.context.actor.user_id
    row.decided_at = row.decided_by = row.decision_reason = None
    uow.session.flush()
    _audit(uow, clock, "submitted", row)
    return row


def withdraw_voucher(uow: SocietyUnitOfWork, clock: Clock, voucher_id: uuid.UUID) -> Voucher:
    """Takes a voucher back for changes, or drops a draft."""
    uow.authorise(PREPARE)
    row = _open_voucher(uow, voucher_id, "draft", "submitted")
    row.status = "withdrawn" if row.status == "draft" else "draft"
    uow.session.flush()
    _audit(uow, clock, "withdrawn", row)
    return row


def prepare_reversal(
    uow: SocietyUnitOfWork, clock: Clock, entry_id: uuid.UUID, day: date, reason: str
) -> Voucher:
    """The same lines with the sides swapped. Entries of other documents are undone there."""
    uow.authorise(REVERSE)
    uow.lock("accounting-reversal")
    entry = get_row(uow, JournalEntry, entry_id)
    # A wrong audit adjustment is corrected by another one, in the same closed year.
    if entry.source_type != SOURCE or entry.entry_type in (
        EntryType.REVERSAL,
        EntryType.AUDIT_ADJUSTMENT,
    ):
        raise NotReversible
    if day < entry.entry_date:
        raise Invalid(fields=[FieldError("body.entry_date", "before_start", "Choose a later day")])
    if find_reversal(uow, entry_id) or uow.session.scalar(
        select(Voucher.id).where(
            Voucher.society_id == uow.society_id,
            Voucher.reverses_id == entry_id,
            Voucher.status.in_(("draft", "submitted")),
        )
    ):
        raise AlreadyReversed
    row = Voucher(
        **created(uow, clock),
        status="draft",
        entry_type=EntryType.REVERSAL,
        entry_date=day,
        narration=f"Reversal of {entry.number}: {entry.narration}"[:500],
        reference=entry.number,
        reason=reason,
        reverses_id=entry_id,
        lines=[store_line(line) for line in swapped(lines_of(uow, entry_id))],
    )
    uow.session.add(row)
    _require_right(uow, row)
    row.status = "submitted"
    row.submitted_at, row.submitted_by = clock.now(), uow.context.actor.user_id
    uow.session.flush()
    _audit(uow, clock, "submitted", row)
    return row


def find_reversal(uow: SocietyUnitOfWork, entry_id: uuid.UUID) -> JournalEntry | None:
    return uow.session.scalar(
        select(JournalEntry).where(
            JournalEntry.society_id == uow.society_id, JournalEntry.reverses_id == entry_id
        )
    )


# Deciding


def post_voucher(uow: SocietyUnitOfWork, clock: Clock, voucher_id: uuid.UUID) -> Voucher:
    uow.authorise(POST)
    require_recent_second_factor(uow, clock)
    row = _open_voucher(uow, voucher_id, "submitted")
    _require_second_person(uow, row)
    details = _require_right(uow, row)
    if row.reverses_id and find_reversal(uow, row.reverses_id):
        raise AlreadyReversed
    entry = post(
        uow,
        clock,
        Posting(
            entry_type=details.entry_type,
            entry_date=details.entry_date,
            narration=details.narration,
            lines=details.lines,
            source_type=SOURCE,
            source_id=row.id,
            purpose="post",
            prepared_by=row.submitted_by,
            reference=details.reference,
            reason=details.reason,
            reverses_id=row.reverses_id,
        ),
    )
    row.status, row.entry_id = "posted", entry.id
    row.decided_at, row.decided_by = clock.now(), uow.context.actor.user_id
    uow.session.flush()
    return row


def reject_voucher(
    uow: SocietyUnitOfWork, clock: Clock, voucher_id: uuid.UUID, reason: str
) -> Voucher:
    """Back to whoever prepared it. A refused reversal is over, because it has nothing to change."""
    uow.authorise(POST)
    row = _open_voucher(uow, voucher_id, "submitted")
    _require_second_person(uow, row)
    row.status = "withdrawn" if row.reverses_id else "draft"
    row.decided_at, row.decided_by = clock.now(), uow.context.actor.user_id
    row.decision_reason = reason
    uow.session.flush()
    _audit(uow, clock, "rejected", row, reason)
    return row


def _require_second_person(uow: SocietyUnitOfWork, row: Voucher) -> None:
    if uow.context.actor.user_id in (row.submitted_by, row.created_by):
        raise SecondPersonNeeded


def _require_right(uow: SocietyUnitOfWork, row: Voucher) -> VoucherDetails:
    details = details_of(row)
    found = _examine(uow, Books(uow), details)
    if found.problems:
        raise Invalid(fields=found.problems)
    return details


def _open_voucher(uow: SocietyUnitOfWork, voucher_id: uuid.UUID, *status: str) -> Voucher:
    row = get_row(uow, Voucher, voucher_id, lock=True)
    if row.status not in status:
        raise VoucherNotOpen
    return row


# Reading


@dataclass(frozen=True)
class VoucherShown:
    voucher: Voucher
    details: VoucherDetails
    examined: Examined
    entry: JournalEntry | None


def read_voucher(uow: SocietyUnitOfWork, voucher_id: uuid.UUID) -> VoucherShown:
    uow.authorise(READ_JOURNAL)
    row = get_row(uow, Voucher, voucher_id)
    details = details_of(row)
    if row.entry_id:
        entry = get_row(uow, JournalEntry, row.entry_id)
        lines = lines_of(uow, entry.id)
        return VoucherShown(row, details, Examined(lines, entry.total, entry.total, ()), entry)
    return VoucherShown(row, details, _examine(uow, Books(uow), details), None)


def list_vouchers(
    uow: SocietyUnitOfWork, status: str, *, limit: int, cursor: str | None
) -> Page[Voucher]:
    uow.authorise(READ_JOURNAL)
    query = select(Voucher).where(Voucher.society_id == uow.society_id, Voucher.status == status)
    if cursor:
        query = query.where(Voucher.id < id_from_cursor(cursor))
    rows = uow.session.scalars(query.order_by(Voucher.id.desc()).limit(limit + 1)).all()
    more = len(rows) > limit
    return Page(rows[:limit], encode_cursor(rows[limit - 1].id) if more else None)


def waiting_in(uow: SocietyUnitOfWork, period: Period) -> int:
    """Vouchers dated in this period that nobody has posted yet."""
    adjustment = period.kind == "adjustment"
    rows = uow.session.scalars(
        select(Voucher.entry_type).where(
            Voucher.society_id == uow.society_id,
            Voucher.status.in_(("draft", "submitted")),
            Voucher.entry_date.between(period.starts_on, period.ends_on),
        )
    )
    return sum((kind in IN_ADJUSTMENT_PERIOD) == adjustment for kind in rows)


def details_of(row: Voucher) -> VoucherDetails:
    return VoucherDetails(
        EntryType(row.entry_type),
        row.entry_date,
        row.narration,
        row.reference,
        row.reason,
        [read_line(line) for line in row.lines],
    )


def store_line(line: Line) -> dict[str, Any]:
    """For a draft. Only the journal holds amounts that count."""
    return {
        "account_id": str(line.account_id),
        "fund_id": str(line.fund_id),
        "debit": f"{line.debit:.2f}",
        "credit": f"{line.credit:.2f}",
        "sub_ledger_kind": line.sub_ledger.kind if line.sub_ledger else None,
        "sub_ledger_id": str(line.sub_ledger.id) if line.sub_ledger else None,
        "cost_centre_id": str(line.cost_centre_id) if line.cost_centre_id else None,
    }


def read_line(stored: Mapping[str, Any]) -> Line:
    def identifier(name: str) -> uuid.UUID | None:
        return uuid.UUID(stored[name]) if stored[name] else None

    return Line(
        uuid.UUID(stored["account_id"]),
        uuid.UUID(stored["fund_id"]),
        Decimal(stored["debit"]),
        Decimal(stored["credit"]),
        sub_ledger_of(stored["sub_ledger_kind"], identifier("sub_ledger_id")),
        identifier("cost_centre_id"),
    )


def _audit(
    uow: SocietyUnitOfWork, clock: Clock, what: str, row: Voucher, reason: str | None = None
) -> None:
    total = sum((Decimal(line["debit"]) for line in row.lines), Decimal("0.00"))
    changes: dict[str, str | Decimal | date | None] = {
        "type": row.entry_type,
        "date": row.entry_date,
        "total": total,
    }
    audit(uow, clock, f"voucher.{what}", "voucher", row.id, changes, reason=reason)
