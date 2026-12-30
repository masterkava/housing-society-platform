"""What the society owes each vendor, holds back from them, and has paid them in advance.

Every rupee on the three vendor accounts belongs to an item here, so both always agree.
"""

import uuid
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import and_, func, select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict
from app.core.records import created
from app.modules.accounting.public import (
    ZERO,
    Books,
    CheckResult,
    EntryType,
    Line,
    Posting,
    SubLedger,
    SubLedgerKind,
    SystemKey,
    balances_of_control,
    lines_of,
    post,
    swapped,
)
from app.modules.expenses.application.common import entry_day
from app.modules.expenses.infrastructure.tables import (
    PaymentVoucher,
    Vendor,
    VendorInvoice,
    VendorItem,
    VendorSettlement,
)
from app.modules.people.public import known_parties
from app.shared.identifiers import new_id

SIDES = {
    "payable": SystemKey.VENDOR_PAYABLES,
    "retention": SystemKey.RETENTION_PAYABLE,
    "advance": SystemKey.VENDOR_ADVANCES,
}


class SettledElsewhere(Conflict):
    code = "expenses.settled_elsewhere"
    title = "Something else was settled with this in the meantime"


@dataclass(frozen=True)
class Left:
    item: VendorItem
    unpaid: Decimal


def items_left(
    uow: SocietyUnitOfWork,
    *,
    vendor_id: uuid.UUID | None = None,
    document_ids: Collection[uuid.UUID] | None = None,
    as_of: date | None = None,
    also_settled: bool = False,
) -> list[Left]:
    """The oldest due first."""
    settled = and_(
        VendorSettlement.society_id == VendorItem.society_id,
        VendorSettlement.item_id == VendorItem.id,
    )
    conditions = [VendorItem.society_id == uow.society_id]
    if as_of is not None:
        settled = and_(settled, VendorSettlement.entered_on <= as_of)
        conditions.append(VendorItem.entered_on <= as_of)
    if vendor_id is not None:
        conditions.append(VendorItem.vendor_id == vendor_id)
    if document_ids is not None:
        conditions.append(VendorItem.document_id.in_(document_ids))
    used = func.coalesce(func.sum(VendorSettlement.amount), 0)
    query = (
        select(VendorItem, VendorItem.amount - used)
        .outerjoin(VendorSettlement, settled)
        .where(*conditions)
        .group_by(VendorItem.id)
        .order_by(VendorItem.due_on, VendorItem.id)
    )
    if not also_settled:
        query = query.having(VendorItem.amount != used)
    return [Left(item, unpaid) for item, unpaid in uow.session.execute(query)]


@dataclass(frozen=True)
class Document:
    kind: str
    id: uuid.UUID
    entered_on: date
    entry_id: uuid.UUID


@dataclass(frozen=True)
class NewItem:
    side: str
    fund_id: uuid.UUID
    amount: Decimal
    due_on: date
    taxed: bool = False


def add_items(
    uow: SocietyUnitOfWork,
    clock: Clock,
    vendor_id: uuid.UUID,
    of: Document,
    reference: str | None,
    new: Sequence[NewItem],
) -> list[VendorItem]:
    rows = [
        VendorItem(
            id=new_id(),
            society_id=uow.society_id,
            vendor_id=vendor_id,
            side=one.side,
            fund_id=one.fund_id,
            amount=one.amount,
            taxed=one.taxed,
            due_on=one.due_on,
            entered_on=of.entered_on,
            document_kind=of.kind,
            document_id=of.id,
            reference=reference,
            entry_id=of.entry_id,
            created_at=clock.now(),
        )
        for one in new
        if one.amount
    ]
    uow.session.add_all(rows)
    uow.session.flush()
    return rows


def settle(
    uow: SocietyUnitOfWork, clock: Clock, of: Document, parts: Mapping[uuid.UUID, Decimal]
) -> None:
    """The caller holds the vendor, and knows that so much is left of each item."""
    uow.session.add_all(
        VendorSettlement(
            id=new_id(),
            society_id=uow.society_id,
            item_id=item_id,
            amount=amount,
            entered_on=of.entered_on,
            document_kind=of.kind,
            document_id=of.id,
            entry_id=of.entry_id,
            created_at=clock.now(),
        )
        for item_id, amount in parts.items()
        if amount
    )
    uow.session.flush()


def party_line(
    books: Books,
    side: str,
    fund_id: uuid.UUID,
    party_id: uuid.UUID,
    *,
    debit: Decimal = ZERO,
    credit: Decimal = ZERO,
) -> Line:
    return Line(
        books.system[SIDES[side]].id,
        fund_id,
        debit,
        credit,
        SubLedger(SubLedgerKind.PARTY, party_id),
    )


def take_back(
    uow: SocietyUnitOfWork, clock: Clock, row: VendorInvoice | PaymentVoucher, kind: str
) -> Document:
    """The opposite entry. What this document settled is owed again, and what it added is gone.
    Refused if something else was settled with what it added."""
    if row.entry_id is None or row.cancel_on is None:
        raise ValueError("Only a posted document whose cancellation was asked for")
    settlements = uow.session.execute(
        select(VendorSettlement.item_id, func.sum(VendorSettlement.amount))
        .where(
            VendorSettlement.society_id == uow.society_id,
            VendorSettlement.document_id == row.id,
        )
        .group_by(VendorSettlement.item_id)
    )
    parts: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for item_id, amount in settlements:
        parts[item_id] -= amount
    for left in items_left(uow, document_ids=[row.id], also_settled=True):
        if left.unpaid - parts[left.item.id] != left.item.amount:
            raise SettledElsewhere
        parts[left.item.id] += left.item.amount
    day = entry_day(uow, clock, row.cancel_on, "body.on")
    entry = post(
        uow,
        clock,
        Posting(
            entry_type=EntryType.REVERSAL,
            entry_date=day,
            narration=f"Cancelled: {row.number}",
            lines=swapped(lines_of(uow, row.entry_id)),
            source_type=f"expenses.{row.__tablename__}",
            source_id=row.id,
            purpose="cancel",
            prepared_by=row.cancel_asked_by,
            reference=row.number,
            reason=row.cancel_reason,
            reverses_id=row.entry_id,
        ),
    )
    document = Document(kind, row.id, day, entry.id)
    settle(uow, clock, document, parts)
    return document


def preparer(uow: SocietyUnitOfWork, row: VendorInvoice | PaymentVoucher) -> uuid.UUID | None:
    """For the journal, which names two different people or only the one who posts. The document
    itself always says who handed it in and who agreed."""
    return None if row.submitted_by == uow.context.actor.user_id else row.submitted_by


def names_of_vendors(uow: SocietyUnitOfWork, vendors: Collection[Vendor]) -> dict[uuid.UUID, str]:
    parties = known_parties(uow, {one.party_id for one in vendors})
    return {one.id: parties[one.party_id].display_name for one in vendors}


def all_vendors(uow: SocietyUnitOfWork) -> dict[uuid.UUID, Vendor]:
    """There are at most a few hundred."""
    rows = uow.session.scalars(select(Vendor).where(Vendor.society_id == uow.society_id))
    return {row.id: row for row in rows}


@dataclass(frozen=True)
class VendorName:
    id: uuid.UUID
    name: str
    active: bool


def vendor_names(uow: SocietyUnitOfWork) -> list[VendorName]:
    """By name. For another module, which has checked its own permission."""
    rows = all_vendors(uow).values()
    names = names_of_vendors(uow, rows)
    found = [VendorName(row.id, names[row.id], row.active) for row in rows]
    return sorted(found, key=lambda one: one.name.casefold())


# What the ledger and the old books bring


def vendor_items_agree(uow: SocietyUnitOfWork) -> CheckResult:
    """What is left of the items is the balance of the three accounts, by vendor and fund."""
    books = Books(uow)
    parties = {row.id: row.party_id for row in all_vendors(uow).values()}
    ours: dict[tuple[uuid.UUID, uuid.UUID, uuid.UUID], Decimal] = defaultdict(lambda: ZERO)
    for left in items_left(uow):
        sign = 1 if left.item.side == "advance" else -1
        account = books.system[SIDES[left.item.side]].id
        ours[account, parties[left.item.vendor_id], left.item.fund_id] += sign * left.unpaid
    ledger = {
        (books.system[key].id, party, fund): amount
        for key in SIDES.values()
        for (party, fund), amount in balances_of_control(uow, books.system[key].id).items()
    }
    ours = {key: amount for key, amount in ours.items() if amount}
    wrong = next((k for k in ours.keys() | ledger if ours.get(k) != ledger.get(k)), None)
    if wrong is None:
        return CheckResult("vendor_items", True)
    party = known_parties(uow, [wrong[1]]).get(wrong[1])
    return CheckResult("vendor_items", False, party.display_name if party else None)


def bring_vendors(
    uow: SocietyUnitOfWork, clock: Clock, entry_id: uuid.UUID, on: date, lines: Sequence[Line]
) -> None:
    """What was owed to vendors in the old books. Whoever is named there becomes a vendor."""
    books = Books(uow)
    sides = {books.system[key].id: side for side, key in SIDES.items()}
    owed: dict[tuple[uuid.UUID, str, uuid.UUID], Decimal] = defaultdict(lambda: ZERO)
    for line in lines:
        side = sides.get(line.account_id)
        if side and line.sub_ledger:
            net = line.credit - line.debit
            owed[line.sub_ledger.id, side, line.fund_id] += -net if side == "advance" else net
    vendors = {row.party_id: row for row in all_vendors(uow).values()}
    for party_id in {party for party, _, _ in owed} - vendors.keys():
        vendors[party_id] = Vendor(**created(uow, clock), party_id=party_id, **USUAL)
        uow.session.add(vendors[party_id])
    uow.session.flush()
    for (party_id, side, fund_id), amount in owed.items():
        vendor = vendors[party_id]
        of = Document("opening", entry_id, on, entry_id)
        add_items(uow, clock, vendor.id, of, None, [NewItem(side, fund_id, amount, on)])


USUAL = {
    "kind": "business",
    "individual": False,
    "payment_days": 15,
    "active": True,
}
