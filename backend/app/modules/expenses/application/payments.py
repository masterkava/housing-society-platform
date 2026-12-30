"""Paying vendors and the tax office. The program records a payment and never makes one: somebody
asks, another person approves, and whoever then pays writes down when and how."""

import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError
from app.core.paging import id_from_cursor
from app.core.records import created, get_row
from app.modules.accounting.public import (
    ZERO,
    Books,
    DocumentKind,
    EntryType,
    Line,
    Posting,
    SystemKey,
    number_document,
    post,
)
from app.modules.expenses.application.bills import (
    check_cancel_day,
    drop_withholding,
    withhold,
)
from app.modules.expenses.application.common import (
    APPROVE_PAYMENT,
    PREPARE_PAYMENT,
    READ_PAYMENTS,
    SECOND_PAYMENT,
    NotOpen,
    audit,
    entry_day,
    refuse,
    refuse_if,
    today,
)
from app.modules.expenses.application.items import (
    Document,
    Left,
    NewItem,
    SettledElsewhere,
    add_items,
    items_left,
    party_line,
    preparer,
    settle,
    take_back,
)
from app.modules.expenses.application.policy import (
    agree,
    agree_second,
    ask_to_cancel,
    current_rules,
    hand_in,
    keep,
    may_refuse,
    require_asked,
)
from app.modules.expenses.domain.figures import RUPEE
from app.modules.expenses.domain.withholding import rules_on
from app.modules.expenses.infrastructure.tables import PaymentVoucher, Vendor, Withholding
from app.modules.identity.public import require_recent_second_factor
from app.shared.pagination import Page, encode_cursor

WAITING = ("submitted", "seconding", "approved")
_MONEY_KIND = {"cash": "cash", "cheque": "bank", "bank_transfer": "bank"}


class NothingLeft(Conflict):
    code = "expenses.nothing_left"
    title = "So much is no longer owed, or another payment for it is waiting"


@dataclass(frozen=True)
class PaymentDetails:
    kind: str
    method: str
    money_account_id: uuid.UUID
    purpose: str
    vendor_id: uuid.UUID | None = None
    # Of `bills`: how much of which item.
    items: Mapping[uuid.UUID, Decimal] | None = None
    # Of `advance`.
    fund_id: uuid.UUID | None = None
    amount: Decimal | None = None
    tds_rule: str | None = None
    # Of `tax`: the deductions that are paid to the government.
    withholding_ids: Sequence[uuid.UUID] = ()


# Asking


def prepare_payment(uow: SocietyUnitOfWork, clock: Clock, new: PaymentDetails) -> PaymentVoucher:
    uow.authorise(PREPARE_PAYMENT)
    books = Books(uow)
    account = books.accounts.get(new.money_account_id)
    if account is None or not account.active or account.money != _MONEY_KIND[new.method]:
        raise refuse("body.money_account_id", "wrong_account", "Choose another account")
    values = {
        **created(uow, clock),
        "kind": new.kind,
        "method": new.method,
        "money_account_id": new.money_account_id,
        "purpose": new.purpose,
        "status": "submitted",
        "second_reasons": [],
        "alone": False,
        "tds": ZERO,
        "items": [],
    }
    taxes: Sequence[Withholding] = ()
    if new.kind == "tax":
        taxes = _hold_taxes(uow, new.withholding_ids)
        values["amount"] = sum((one.amount for one in taxes), ZERO)
        values["items"] = [{"id": str(one.id), "amount": f"{one.amount:.2f}"} for one in taxes]
    else:
        if new.vendor_id is None:
            raise refuse("body.vendor_id", "needs_party", "Choose a vendor")
        vendor = get_row(uow, Vendor, new.vendor_id, lock=True)
        values["vendor_id"] = vendor.id
        if new.kind == "advance":
            values |= _advance(clock, books, vendor, new)
        else:
            parts = _parts(uow, vendor.id, new.items or {})
            values["amount"] = sum(parts.values(), ZERO)
            values["items"] = [
                {"id": str(item), "amount": f"{amount:.2f}"} for item, amount in parts.items()
            ]
    row = PaymentVoucher(**values, net=values["amount"] - values["tds"])
    limit = current_rules(uow).second_above
    above = new.kind != "tax" and limit is not None and row.amount > limit
    hand_in(uow, clock, row, ["above_limit"] if above else [])
    uow.session.add(row)
    uow.session.flush()
    for tax in taxes:
        tax.payment_id = row.id
    uow.session.flush()
    # Amounts are read back with two decimals, as the database keeps them.
    uow.session.refresh(row)
    _audit(uow, clock, "prepared", row)
    return row


def _advance(
    clock: Clock, books: Books, vendor: Vendor, new: PaymentDetails
) -> dict[str, uuid.UUID | Decimal | str | None]:
    problems = []
    fund = books.funds.get(new.fund_id) if new.fund_id else None
    if fund is None or not fund.active:
        problems.append(FieldError("body.fund_id", "unknown_fund", "Choose a fund"))
    if not new.amount or new.amount <= 0:
        problems.append(FieldError("body.amount", "amount_needed", "Enter an amount"))
    if not vendor.active:
        problems.append(FieldError("body.vendor_id", "not_active", "This vendor is not used"))
    rule = rules_on(today(clock)).get(new.tds_rule or "")
    if new.tds_rule and rule is None:
        problems.append(FieldError("body.tds_rule", "unknown_rule", "Choose another"))
    refuse_if(problems)
    amount = new.amount or ZERO
    tds = ZERO
    if rule is not None:
        rate = rule.rate(individual=vendor.individual, has_pan=vendor.pan_encrypted is not None)
        tds = (amount * rate / 100).quantize(RUPEE, ROUND_HALF_UP)
    return {"fund_id": new.fund_id, "amount": amount, "tds": tds, "tds_rule": new.tds_rule}


def _parts(
    uow: SocietyUnitOfWork, vendor_id: uuid.UUID, wanted: Mapping[uuid.UUID, Decimal]
) -> dict[uuid.UUID, Decimal]:
    if not wanted or any(amount <= 0 for amount in wanted.values()):
        raise refuse("body.items", "amount_needed", "Choose what to pay, and how much")
    free = {one.left.item.id: one.free for one in _payable(uow, vendor_id)}
    for item_id, amount in wanted.items():
        if item_id not in free:
            raise refuse("body.items", "unknown_bill", "Choose what is owed to this vendor")
        if amount > free[item_id]:
            raise NothingLeft
    return dict(wanted)


def _hold_taxes(uow: SocietyUnitOfWork, ids: Sequence[uuid.UUID]) -> Sequence[Withholding]:
    rows = uow.session.scalars(
        select(Withholding)
        .where(Withholding.society_id == uow.society_id, Withholding.id.in_(ids))
        .order_by(Withholding.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    if not rows or len(rows) != len(set(ids)):
        raise refuse("body.withholding_ids", "unknown_tax", "Choose what is still to be paid")
    if any(one.payment_id or one.cancelled_on for one in rows):
        raise NothingLeft
    return rows


@dataclass(frozen=True)
class Payable:
    left: Left
    # What no other payment has asked for.
    free: Decimal


def list_payables(uow: SocietyUnitOfWork, vendor_id: uuid.UUID | None = None) -> list[Payable]:
    """What can be paid now, the oldest due first."""
    uow.authorise(READ_PAYMENTS)
    return _payable(uow, vendor_id)


def _payable(uow: SocietyUnitOfWork, vendor_id: uuid.UUID | None) -> list[Payable]:
    asked: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    query = select(PaymentVoucher).where(
        PaymentVoucher.society_id == uow.society_id,
        PaymentVoucher.kind == "bills",
        PaymentVoucher.status.in_(WAITING),
    )
    if vendor_id is not None:
        query = query.where(PaymentVoucher.vendor_id == vendor_id)
    for row in uow.session.scalars(query):
        for item_id, amount in _items(row).items():
            asked[item_id] += amount
    return [
        Payable(one, max(one.unpaid - asked[one.item.id], ZERO))
        for one in items_left(uow, vendor_id=vendor_id)
        if one.item.side != "advance"
    ]


def _items(row: PaymentVoucher) -> dict[uuid.UUID, Decimal]:
    return {uuid.UUID(one["id"]): Decimal(one["amount"]) for one in row.items}


def withdraw_payment(uow: SocietyUnitOfWork, clock: Clock, payment_id: uuid.UUID) -> PaymentVoucher:
    """Not needed after all. Also after it was approved, as long as nobody has paid."""
    uow.authorise(PREPARE_PAYMENT)
    row = _locked(uow, payment_id, *WAITING)
    _drop(uow, row, "withdrawn")
    _audit(uow, clock, "withdrawn", row)
    return row


def _drop(uow: SocietyUnitOfWork, row: PaymentVoucher, status: str) -> None:
    row.status = status
    for tax in _taxes(uow, row):
        tax.payment_id = None
    uow.session.flush()


def _taxes(uow: SocietyUnitOfWork, row: PaymentVoucher) -> Sequence[Withholding]:
    if row.kind != "tax":
        return ()
    return uow.session.scalars(
        select(Withholding)
        .where(Withholding.society_id == uow.society_id, Withholding.payment_id == row.id)
        .order_by(Withholding.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()


# Deciding


def approve_payment(uow: SocietyUnitOfWork, clock: Clock, payment_id: uuid.UUID) -> PaymentVoucher:
    uow.authorise(APPROVE_PAYMENT)
    require_recent_second_factor(uow, clock)
    row = _locked(uow, payment_id, "submitted")
    if agree(uow, clock, row, row.amount):
        row.status = "approved"
    uow.session.flush()
    _audit(uow, clock, "approved_alone" if row.alone else "approved", row)
    return row


def second_payment(uow: SocietyUnitOfWork, clock: Clock, payment_id: uuid.UUID) -> PaymentVoucher:
    uow.authorise(SECOND_PAYMENT)
    require_recent_second_factor(uow, clock)
    row = _locked(uow, payment_id, "seconding")
    agree_second(uow, clock, row)
    row.status = "approved"
    uow.session.flush()
    _audit(uow, clock, "seconded", row)
    return row


def reject_payment(
    uow: SocietyUnitOfWork, clock: Clock, payment_id: uuid.UUID, reason: str
) -> PaymentVoucher:
    uow.authorise(READ_PAYMENTS)
    row = _locked(uow, payment_id, "submitted", "seconding")
    if row.status == "submitted":
        uow.authorise(APPROVE_PAYMENT)
    may_refuse(uow, row, SECOND_PAYMENT)
    row.decision_reason = reason
    _drop(uow, row, "refused")
    _audit(uow, clock, "refused", row, reason)
    return row


# Paying


def record_paid(
    uow: SocietyUnitOfWork,
    clock: Clock,
    payment_id: uuid.UUID,
    paid_on: date,
    reference: str | None,
) -> PaymentVoucher:
    uow.authorise(PREPARE_PAYMENT)
    vendor, row = _hold(uow, payment_id, "approved")
    if paid_on > today(clock):
        raise refuse("body.paid_on", "in_future", "Not after today")
    if row.method != "cash" and not reference:
        raise refuse("body.reference", "reference_needed", "Enter the number")
    books = Books(uow)
    found: dict[uuid.UUID, Left] = {}
    taxes = _taxes(uow, row)
    since = [one.withheld_on for one in taxes]
    if row.kind == "bills" and vendor:
        found = {one.item.id: one for one in items_left(uow, vendor_id=vendor.id)}
        if any(
            item not in found or found[item].unpaid < amount for item, amount in _items(row).items()
        ):
            raise SettledElsewhere
        since = [found[item].item.entered_on for item in _items(row)]
    # Money that was paid before the bill was entered is written down after it.
    day = entry_day(uow, clock, max([paid_on, *since]), "body.paid_on")
    lines, funds = _lines(books, vendor, row, found, taxes)
    lines += [Line(row.money_account_id, fund, credit=amount) for fund, amount in funds.items()]
    number = number_document(uow, DocumentKind.PAYMENT_VOUCHER, day)
    entry = post(
        uow,
        clock,
        Posting(
            entry_type=EntryType.ORDINARY,
            entry_date=day,
            narration=row.purpose,
            lines=[one for one in lines if one.debit or one.credit],
            source_type="expenses.payment_voucher",
            source_id=row.id,
            purpose="pay",
            prepared_by=preparer(uow, row),
            reference=reference,
        ),
    )
    row.year_id, row.serial, row.number = number.year_id, number.serial, number.text
    row.entered_on, row.entry_id, row.status = day, entry.id, "paid"
    row.paid_on, row.reference, row.paid_by = paid_on, reference, uow.context.actor.user_id
    uow.session.flush()
    document = Document("payment", row.id, day, entry.id)
    if row.kind == "bills":
        settle(uow, clock, document, _items(row))
    for tax in taxes:
        tax.deposited_on = paid_on
    if row.kind == "advance" and vendor and row.fund_id:
        new = NewItem("advance", row.fund_id, row.amount, day, taxed=row.tds > 0)
        add_items(uow, clock, vendor.id, document, row.number, [new])
        if row.tds:
            withhold(
                uow, clock, vendor, document, row.tds_rule or "", row.amount, row.tds,
                {row.fund_id: row.tds}, today(clock),
            )  # fmt: skip
    uow.session.flush()
    _audit(uow, clock, "paid", row)
    return row


def _lines(
    books: Books,
    vendor: Vendor | None,
    row: PaymentVoucher,
    found: Mapping[uuid.UUID, Left],
    taxes: Sequence[Withholding],
) -> tuple[list[Line], dict[uuid.UUID, Decimal]]:
    """What is settled, and how much of the money each fund gives."""
    funds: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    tds = books.system[SystemKey.TDS_PAYABLE].id
    lines: list[Line] = []
    if vendor is None:
        for tax in taxes:
            for fund, part in tax.funds.items():
                funds[uuid.UUID(fund)] += Decimal(part)
        return [Line(tds, fund, debit=amount) for fund, amount in funds.items()], dict(funds)
    if row.fund_id:
        lines = [
            party_line(books, "advance", row.fund_id, vendor.party_id, debit=row.amount),
            Line(tds, row.fund_id, credit=row.tds),
        ]
        return lines, {row.fund_id: row.net}
    for item_id, amount in _items(row).items():
        item = found[item_id].item
        lines.append(party_line(books, item.side, item.fund_id, vendor.party_id, debit=amount))
        funds[item.fund_id] += amount
    return lines, dict(funds)


# Taking back


def ask_to_cancel_payment(
    uow: SocietyUnitOfWork, clock: Clock, payment_id: uuid.UUID, on: date, reason: str
) -> PaymentVoucher:
    """The bank returned it, or it was written down by mistake."""
    uow.authorise(PREPARE_PAYMENT)
    row = _locked(uow, payment_id, "paid")
    if row.cancel_asked_at is not None:
        raise NotOpen
    check_cancel_day(clock, row.entered_on, on)
    ask_to_cancel(uow, clock, row, reason)
    row.cancel_on = on
    uow.session.flush()
    _audit(uow, clock, "cancellation_asked", row, reason)
    return row


def cancel_payment(uow: SocietyUnitOfWork, clock: Clock, payment_id: uuid.UUID) -> PaymentVoucher:
    """What it settled is owed again."""
    uow.authorise(APPROVE_PAYMENT)
    require_recent_second_factor(uow, clock)
    _, row = _hold(uow, payment_id, "paid")
    require_asked(uow, row)
    drop_withholding(uow, row.id, row.cancel_on)
    taxes = _taxes(uow, row)
    take_back(uow, clock, row, "payment")
    for tax in taxes:
        tax.payment_id = tax.deposited_on = None
    row.status, row.cancelled_by = "cancelled", uow.context.actor.user_id
    uow.session.flush()
    _audit(uow, clock, "cancelled", row, row.cancel_reason)
    return row


def refuse_payment_cancellation(
    uow: SocietyUnitOfWork, clock: Clock, payment_id: uuid.UUID, reason: str
) -> PaymentVoucher:
    uow.authorise(APPROVE_PAYMENT)
    row = _locked(uow, payment_id, "paid")
    require_asked(uow, row)
    keep(row)
    uow.session.flush()
    _audit(uow, clock, "cancellation_refused", row, reason)
    return row


# Shared


def _locked(uow: SocietyUnitOfWork, payment_id: uuid.UUID, *statuses: str) -> PaymentVoucher:
    row = get_row(uow, PaymentVoucher, payment_id, lock=True)
    if row.status not in statuses:
        raise NotOpen
    return row


def _hold(
    uow: SocietyUnitOfWork, payment_id: uuid.UUID, *statuses: str
) -> tuple[Vendor | None, PaymentVoucher]:
    vendor_id = get_row(uow, PaymentVoucher, payment_id).vendor_id
    vendor = get_row(uow, Vendor, vendor_id, lock=True) if vendor_id else None
    return vendor, _locked(uow, payment_id, *statuses)


def _audit(
    uow: SocietyUnitOfWork, clock: Clock, what: str, row: PaymentVoucher, reason: str | None = None
) -> None:
    values: dict[str, str | Decimal | date | bool | None] = {
        "kind": row.kind,
        "method": row.method,
        "amount": row.amount,
        "status": row.status,
    }
    audit(uow, clock, f"payment.{what}", "payment_voucher", row.id, values, reason)


# Reading

type Show = Literal["all", "waiting", "to_pay", "paid", "to_cancel"]


@dataclass(frozen=True)
class Settles:
    """One line of a payment: a bill, money held back, or tax."""

    label: str | None
    side: str
    fund_id: uuid.UUID | None
    amount: Decimal
    document_id: uuid.UUID


def list_payments(
    uow: SocietyUnitOfWork,
    *,
    show: Show = "all",
    vendor_id: uuid.UUID | None = None,
    cursor: str | None = None,
    limit: int = 50,
) -> Page[PaymentVoucher]:
    """The latest first."""
    uow.authorise(READ_PAYMENTS)
    query = select(PaymentVoucher).where(PaymentVoucher.society_id == uow.society_id)
    if show == "to_cancel":
        query = query.where(
            PaymentVoucher.cancel_asked_at.is_not(None), PaymentVoucher.status == "paid"
        )
    elif show != "all":
        statuses = {
            "waiting": ("submitted", "seconding"),
            "to_pay": ("approved",),
            "paid": ("paid",),
        }[show]
        query = query.where(PaymentVoucher.status.in_(statuses))
    if vendor_id is not None:
        query = query.where(PaymentVoucher.vendor_id == vendor_id)
    if cursor:
        query = query.where(PaymentVoucher.id < id_from_cursor(cursor))
    rows = uow.session.scalars(query.order_by(PaymentVoucher.id.desc()).limit(limit + 1)).all()
    shown = rows[:limit]
    return Page(shown, encode_cursor(shown[-1].id) if len(rows) > limit else None)


def read_payment(
    uow: SocietyUnitOfWork, payment_id: uuid.UUID
) -> tuple[PaymentVoucher, list[Settles]]:
    uow.authorise(READ_PAYMENTS)
    row = get_row(uow, PaymentVoucher, payment_id)
    amounts = _items(row)
    if row.kind == "tax":
        taxes = uow.session.scalars(
            select(Withholding).where(
                Withholding.society_id == uow.society_id, Withholding.id.in_(amounts)
            )
        )
        return row, [
            Settles(one.section, "tax", None, amounts[one.id], one.document_id) for one in taxes
        ]
    if row.kind == "advance":
        return row, []
    items = {
        one.item.id: one.item for one in items_left(uow, vendor_id=row.vendor_id, also_settled=True)
    }
    return row, [
        Settles(items[one].reference, items[one].side, items[one].fund_id, amount,
                items[one].document_id)
        for one, amount in amounts.items()
    ]  # fmt: skip
