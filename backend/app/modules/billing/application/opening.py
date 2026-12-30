"""The balances that a society brings from its old books (FINANCIAL_ARCHITECTURE.md section 6).

The accountant types the old trial balance, and what each flat owes. Both have to agree. The
treasurer then posts it as one entry, and every unpaid due becomes an open item of its own.
"""

import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import Any, Protocol

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid
from app.core.records import Stale, created, touch
from app.modules.accounting.public import (
    ZERO,
    AccountType,
    Books,
    EntryType,
    Line,
    Posting,
    SecondPersonNeeded,
    SubLedger,
    SubLedgerKind,
    SystemKey,
    line_problems,
    periods_of,
    post,
    read_line,
    store_line,
    totals,
    years_of,
)
from app.modules.audit.public import Change, record_audit
from app.modules.billing.application.common import APPROVE_OPENING, PREPARE_OPENING, READ_BOOKS
from app.modules.billing.domain.items import COMPONENT_KINDS
from app.modules.billing.infrastructure.tables import (
    Advance,
    OpeningBalance,
    OpenItem,
    OpenItemComponent,
    ReceivableAccount,
)
from app.modules.identity.public import require_recent_second_factor
from app.modules.property.public import owners_to_bill
from app.modules.society.public import units_by_key
from app.shared.identifiers import new_id
from app.shared.labels import sort_key

SOURCE = "billing.opening_balance"
CONTROLS = {
    SystemKey.MEMBER_RECEIVABLES: "dues",
    SystemKey.ADVANCES_RECEIVED: "advances",
}


# On the other side these would mean that a vendor owes the society, which a bill has to say.
OF_VENDORS = {
    SystemKey.VENDOR_PAYABLES: -1,
    SystemKey.RETENTION_PAYABLE: -1,
    SystemKey.VENDOR_ADVANCES: 1,
}


class AfterOpening(Protocol):
    """Lets a module above this one take over its part of the old balances."""

    def __call__(
        self,
        uow: SocietyUnitOfWork,
        clock: Clock,
        entry_id: uuid.UUID,
        on: date,
        lines: Sequence[Line],
    ) -> None: ...


class OpeningNotOpen(Conflict):
    code = "billing.opening_not_open"
    title = "The opening balances are no longer in a state that allows this"


@dataclass(frozen=True)
class Due:
    """One unpaid bill in the old books. Flat and fund are named as people write them."""

    flat: str
    due_on: date
    reference: str | None
    fund: str
    principal: Decimal
    interest: Decimal
    tax: Decimal

    @property
    def total(self) -> Decimal:
        return self.principal + self.interest + self.tax


@dataclass(frozen=True)
class AdvancePaid:
    flat: str
    reference: str | None
    fund: str
    amount: Decimal


@dataclass(frozen=True)
class OpeningDetails:
    lines: Sequence[Line]
    dues: Sequence[Due]
    advances: Sequence[AdvancePaid]
    interest_known: bool


@dataclass(frozen=True)
class Agreement:
    """Whether what the flats owe adds up to the account that stands for all of them."""

    kind: str
    fund_id: uuid.UUID
    in_books: Decimal
    by_flat: Decimal

    @property
    def difference(self) -> Decimal:
        return self.in_books - self.by_flat


@dataclass(frozen=True)
class Examined:
    on: date
    debit: Decimal
    credit: Decimal
    agreements: Sequence[Agreement]
    problems: Sequence[FieldError]


@dataclass(frozen=True)
class _Resolved:
    """The words of the accountant, matched to the register."""

    # Flat, as typed, to the unit and whom the society bills for it.
    flats: Mapping[str, tuple[uuid.UUID, uuid.UUID]]
    funds: Mapping[str, uuid.UUID]


# Checking


def _examine(
    uow: SocietyUnitOfWork, clock: Clock, books: Books, new: OpeningDetails
) -> tuple[Examined, _Resolved]:
    year = years_of(uow)[-1]
    first = periods_of(uow, year.id)[0].starts_on
    problems = _line_problems(uow, books, new.lines, whole_year=first == year.starts_on)
    known, more = _resolve(uow, clock, books, new)
    problems += more
    for number, due in enumerate(new.dues):
        if due.total <= 0:
            problems.append(_at("dues", number, "principal", "amount_needed", "Enter an amount"))
        if due.due_on > year.ends_on:
            problems.append(_at("dues", number, "due_on", "after_end", "Choose an earlier day"))
        if due.interest and not new.interest_known:
            problems.append(
                _at("dues", number, "interest", "interest_not_known", "Interest is not kept apart")
            )
    for number, advance in enumerate(new.advances):
        if advance.amount <= 0:
            problems.append(_at("advances", number, "amount", "amount_needed", "Enter an amount"))
    debit, credit = totals(new.lines)
    if debit == 0 and credit == 0:
        problems.append(FieldError("body.lines", "two_lines", "Enter at least two lines"))
    elif debit != credit:
        problems.append(FieldError("body.lines", "not_balanced", "Debits and credits differ"))
    agreements = _compare(books, new, known)
    if any(one.difference for one in agreements):
        problems.append(FieldError("body.dues", "dues_differ", "The flats do not add up"))
    return Examined(first, debit, credit, agreements, problems), known


def _at(part: str, number: int, name: str, code: str, message: str) -> FieldError:
    return FieldError(f"body.{part}.{number}.{name}", code, message)


def _line_problems(
    uow: SocietyUnitOfWork, books: Books, lines: Sequence[Line], *, whole_year: bool
) -> list[FieldError]:
    # Here the total of all flats is typed. The flats themselves come from the dues.
    of_flats = {books.system[key].id for key in CONTROLS}
    nobody = SubLedger(SubLedgerKind.RECEIVABLE_ACCOUNT, uow.society_id)
    problems = line_problems(
        uow,
        books,
        [
            replace(line, sub_ledger=nobody) if line.account_id in of_flats else line
            for line in lines
        ],
    )
    for number, line in enumerate(lines):
        account = books.accounts.get(line.account_id)
        if account is None:
            continue
        if account.system_key == SystemKey.INTER_FUND:
            code, message = "added_by_program", "The program adds these lines"
        elif account.system_key == SystemKey.OTHER_RECEIVABLES:
            code, message = "not_offered", "Choose something else"
        elif (
            account.system_key
            and (side := OF_VENDORS.get(SystemKey(account.system_key)))
            and side * (line.debit - line.credit) < 0
        ):
            code, message = "other_side", "Enter this on the other side"
        elif whole_year and account.type in (AccountType.INCOME, AccountType.EXPENSE):
            code, message = "year_starts_empty", "A new year starts without income and expenses"
        else:
            continue
        problems.append(_at("lines", number, "account_id", code, message))
    return problems


def _resolve(
    uow: SocietyUnitOfWork, clock: Clock, books: Books, new: OpeningDetails
) -> tuple[_Resolved, list[FieldError]]:
    funds = {row.name.casefold(): row.id for row in books.funds.values() if row.active}
    rows = [("dues", n, one.flat, one.fund) for n, one in enumerate(new.dues)] + [
        ("advances", n, one.flat, one.fund) for n, one in enumerate(new.advances)
    ]
    units = units_by_key(uow, {sort_key(flat) for _, _, flat, _ in rows})
    owners = owners_to_bill(uow, clock, {unit.id for unit in units.values()})
    problems = []
    flats: dict[str, tuple[uuid.UUID, uuid.UUID]] = {}
    for part, number, flat, fund in rows:
        unit = units.get(sort_key(flat))
        if unit is None:
            problems.append(_at(part, number, "flat", "unknown_flat", "No such flat"))
        elif unit.id not in owners:
            problems.append(_at(part, number, "flat", "no_owner", "This flat has no owner yet"))
        else:
            flats[flat] = (unit.id, owners[unit.id])
        if fund.casefold() not in funds:
            problems.append(_at(part, number, "fund", "unknown_fund", "Choose a fund"))
    return _Resolved(flats, funds), problems


def _compare(books: Books, new: OpeningDetails, known: _Resolved) -> list[Agreement]:
    in_books: dict[tuple[str, uuid.UUID], Decimal] = defaultdict(lambda: ZERO)
    by_flat: dict[tuple[str, uuid.UUID], Decimal] = defaultdict(lambda: ZERO)
    for key, part in CONTROLS.items():
        sign = 1 if key is SystemKey.MEMBER_RECEIVABLES else -1
        for line in new.lines:
            if line.account_id == books.system[key].id:
                in_books[part, line.fund_id] += sign * (line.debit - line.credit)
    for due in new.dues:
        if fund_id := known.funds.get(due.fund.casefold()):
            by_flat["dues", fund_id] += due.total
    for advance in new.advances:
        if fund_id := known.funds.get(advance.fund.casefold()):
            by_flat["advances", fund_id] += advance.amount
    order = {fund_id: place for place, fund_id in enumerate(books.funds)}
    pairs = sorted(
        in_books.keys() | by_flat.keys(),
        key=lambda pair: (pair[0] == "advances", order.get(pair[1], 0)),
    )
    return [Agreement(*pair, in_books[pair], by_flat[pair]) for pair in pairs]


# Preparing


@dataclass(frozen=True)
class OpeningShown:
    row: OpeningBalance
    details: OpeningDetails
    examined: Examined


def find_opening(uow: SocietyUnitOfWork, clock: Clock) -> OpeningShown | None:
    uow.authorise(READ_BOOKS)
    books = Books(uow)
    row = _find(uow)
    if row is None:
        return None
    details = _read(row)
    found, _ = _examine(uow, clock, books, details)
    if row.status == "posted":
        # Accounts and owners may have changed since.
        found = replace(found, problems=())
    return OpeningShown(row, details, found)


def save_opening(
    uow: SocietyUnitOfWork, clock: Clock, new: OpeningDetails, based_on: int
) -> OpeningBalance:
    """`based_on` is 0 for the first draft. It may still be wrong."""
    uow.authorise(PREPARE_OPENING)
    uow.lock("billing-opening")
    Books(uow)
    row = _find(uow)
    values = _store(new)
    if row is None:
        if based_on:
            raise Stale
        row = OpeningBalance(**created(uow, clock), status="draft", **values)
        uow.session.add(row)
    else:
        if row.status != "draft":
            raise OpeningNotOpen
        touch(uow, clock, row, based_on)
        for name, value in values.items():
            setattr(row, name, value)
    uow.session.flush()
    _audit(uow, clock, "saved", row)
    return row


def submit_opening(uow: SocietyUnitOfWork, clock: Clock) -> OpeningBalance:
    uow.authorise(PREPARE_OPENING)
    row = _open(uow, "draft")
    _require_right(uow, clock, row)
    row.status = "submitted"
    row.submitted_at, row.submitted_by = clock.now(), uow.context.actor.user_id
    row.decided_at = row.decided_by = row.decision_reason = None
    uow.session.flush()
    _audit(uow, clock, "submitted", row)
    return row


def withdraw_opening(uow: SocietyUnitOfWork, clock: Clock) -> OpeningBalance:
    uow.authorise(PREPARE_OPENING)
    row = _open(uow, "submitted")
    row.status = "draft"
    uow.session.flush()
    _audit(uow, clock, "withdrawn", row)
    return row


# Deciding


def reject_opening(uow: SocietyUnitOfWork, clock: Clock, reason: str) -> OpeningBalance:
    uow.authorise(APPROVE_OPENING)
    row = _open(uow, "submitted")
    _require_second_person(uow, row)
    row.status = "draft"
    row.decided_at, row.decided_by = clock.now(), uow.context.actor.user_id
    row.decision_reason = reason
    uow.session.flush()
    _audit(uow, clock, "rejected", row, reason)
    return row


def post_opening(
    uow: SocietyUnitOfWork, clock: Clock, after: Sequence[AfterOpening] = ()
) -> OpeningBalance:
    uow.authorise(APPROVE_OPENING)
    require_recent_second_factor(uow, clock)
    row = _open(uow, "submitted")
    _require_second_person(uow, row)
    details, examined, known = _require_right(uow, clock, row)
    books = Books(uow)
    accounts = _open_accounts(uow, clock, known, examined.on)
    entry = post(
        uow,
        clock,
        Posting(
            entry_type=EntryType.OPENING,
            entry_date=examined.on,
            narration="Balances brought from the earlier books",
            lines=_entry_lines(books, details, known, accounts),
            source_type=SOURCE,
            source_id=row.id,
            purpose="post",
            prepared_by=row.submitted_by,
        ),
    )
    _add_items(uow, clock, row, details, known, accounts, entry.id, examined.on)
    for take_over in after:
        take_over(uow, clock, entry.id, examined.on, details.lines)
    row.status, row.entry_id = "posted", entry.id
    row.decided_at, row.decided_by = clock.now(), uow.context.actor.user_id
    uow.session.flush()
    _audit(uow, clock, "posted", row)
    return row


def _open_accounts(
    uow: SocietyUnitOfWork, clock: Clock, known: _Resolved, on: date
) -> dict[uuid.UUID, uuid.UUID]:
    """One account for each flat that owes something or has paid in advance."""
    accounts = {}
    for unit_id, party_id in dict(known.flats.values()).items():
        accounts[unit_id] = new_id()
        uow.session.add(
            ReceivableAccount(
                id=accounts[unit_id],
                society_id=uow.society_id,
                kind="member",
                party_id=party_id,
                unit_id=unit_id,
                opened_on=on,
                created_at=clock.now(),
                created_by=uow.context.actor.user_id,
            )
        )
    uow.session.flush()
    return accounts


def _entry_lines(
    books: Books,
    new: OpeningDetails,
    known: _Resolved,
    accounts: Mapping[uuid.UUID, uuid.UUID],
) -> list[Line]:
    """The lines as typed, but with one for each flat in place of the totals."""
    dues, advances = (books.system[key].id for key in CONTROLS)
    owed: dict[tuple[uuid.UUID, uuid.UUID], Decimal] = defaultdict(lambda: ZERO)
    paid: dict[tuple[uuid.UUID, uuid.UUID], Decimal] = defaultdict(lambda: ZERO)
    for due in new.dues:
        unit_id, _ = known.flats[due.flat]
        owed[accounts[unit_id], known.funds[due.fund.casefold()]] += due.total
    for advance in new.advances:
        unit_id, _ = known.flats[advance.flat]
        paid[accounts[unit_id], known.funds[advance.fund.casefold()]] += advance.amount

    def of(account: uuid.UUID) -> SubLedger:
        return SubLedger(SubLedgerKind.RECEIVABLE_ACCOUNT, account)

    return [
        *(line for line in new.lines if line.account_id not in (dues, advances)),
        *(
            Line(dues, fund, debit=amount, sub_ledger=of(account))
            for (account, fund), amount in owed.items()
        ),
        *(
            Line(advances, fund, credit=amount, sub_ledger=of(account))
            for (account, fund), amount in paid.items()
        ),
    ]


def _add_items(
    uow: SocietyUnitOfWork,
    clock: Clock,
    row: OpeningBalance,
    new: OpeningDetails,
    known: _Resolved,
    accounts: Mapping[uuid.UUID, uuid.UUID],
    entry_id: uuid.UUID,
    on: date,
) -> None:
    components = []
    for due in new.dues:
        parts = {kind: getattr(due, kind) for kind in COMPONENT_KINDS if getattr(due, kind)}
        item = OpenItem(
            id=new_id(),
            society_id=uow.society_id,
            account_id=accounts[known.flats[due.flat][0]],
            source_type="opening",
            source_id=row.id,
            reference=due.reference,
            due_on=due.due_on,
            original_due_on=due.due_on,
            interest_known=new.interest_known,
            component_count=len(parts),
            total=due.total,
            entry_id=entry_id,
            entered_on=on,
            created_at=clock.now(),
        )
        uow.session.add(item)
        components += [
            OpenItemComponent(
                id=new_id(),
                society_id=uow.society_id,
                item_id=item.id,
                kind=kind,
                fund_id=known.funds[due.fund.casefold()],
                bears_interest=True,
                amount=amount,
            )
            for kind, amount in parts.items()
        ]
    uow.session.flush()
    uow.session.add_all(components)
    uow.session.add_all(
        Advance(
            id=new_id(),
            society_id=uow.society_id,
            account_id=accounts[known.flats[advance.flat][0]],
            source_type="opening",
            source_id=row.id,
            reference=advance.reference,
            fund_id=known.funds[advance.fund.casefold()],
            amount=advance.amount,
            entry_id=entry_id,
            entered_on=on,
            created_at=clock.now(),
        )
        for advance in new.advances
    )
    uow.session.flush()


# Shared


def _find(uow: SocietyUnitOfWork, *, lock: bool = False) -> OpeningBalance | None:
    query = select(OpeningBalance).where(OpeningBalance.society_id == uow.society_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return uow.session.scalar(query)


def _open(uow: SocietyUnitOfWork, status: str) -> OpeningBalance:
    row = _find(uow, lock=True)
    if row is None or row.status != status:
        raise OpeningNotOpen
    return row


def _require_second_person(uow: SocietyUnitOfWork, row: OpeningBalance) -> None:
    if uow.context.actor.user_id in (row.submitted_by, row.created_by, row.updated_by):
        raise SecondPersonNeeded


def _require_right(
    uow: SocietyUnitOfWork, clock: Clock, row: OpeningBalance
) -> tuple[OpeningDetails, Examined, _Resolved]:
    details = _read(row)
    found, known = _examine(uow, clock, Books(uow), details)
    if found.problems:
        raise Invalid(fields=found.problems)
    return details, found, known


def _store(new: OpeningDetails) -> dict[str, Any]:
    return {
        "interest_known": new.interest_known,
        "lines": [store_line(line) for line in new.lines],
        "dues": [
            {
                "flat": one.flat,
                "due_on": str(one.due_on),
                "reference": one.reference,
                "fund": one.fund,
                **{kind: f"{getattr(one, kind):.2f}" for kind in COMPONENT_KINDS},
            }
            for one in new.dues
        ],
        "advances": [
            {
                "flat": one.flat,
                "reference": one.reference,
                "fund": one.fund,
                "amount": f"{one.amount:.2f}",
            }
            for one in new.advances
        ],
    }


def _read(row: OpeningBalance) -> OpeningDetails:
    return OpeningDetails(
        [read_line(line) for line in row.lines],
        [
            Due(
                one["flat"],
                date.fromisoformat(one["due_on"]),
                one["reference"],
                one["fund"],
                *(Decimal(one[kind]) for kind in COMPONENT_KINDS),
            )
            for one in row.dues
        ],
        [
            AdvancePaid(one["flat"], one["reference"], one["fund"], Decimal(one["amount"]))
            for one in row.advances
        ],
        row.interest_known,
    )


def _audit(
    uow: SocietyUnitOfWork,
    clock: Clock,
    what: str,
    row: OpeningBalance,
    reason: str | None = None,
) -> None:
    record_audit(
        uow,
        clock,
        action=f"billing.opening.{what}",
        object_type="billing.opening_balance",
        object_id=row.id,
        changes={
            "lines": Change(None, str(len(row.lines))),
            "dues": Change(None, str(len(row.dues))),
            "advances": Change(None, str(len(row.advances))),
        },
        reason=reason,
    )
