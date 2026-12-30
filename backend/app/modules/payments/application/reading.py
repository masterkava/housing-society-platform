"""Payments and receipts, for the office and for the member who paid."""

import uuid
from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import aliased

from app.core.database import SocietyUnitOfWork
from app.core.errors import NotFound
from app.core.fields import contains
from app.core.paging import id_from_cursor
from app.core.records import get_row
from app.modules.accounting.public import ZERO
from app.modules.billing.public import my_account_ids
from app.modules.payments.application.recording import READ
from app.modules.payments.infrastructure.bank_tables import MatchLine
from app.modules.payments.infrastructure.tables import IncomingPayment, Receipt
from app.shared.pagination import Page, encode_cursor

READ_OWN = "payments.own.read"
type Show = Literal["all", "in_hand", "unidentified", "to_cancel"]


@dataclass(frozen=True)
class PaymentShown:
    payment: IncomingPayment
    receipts: Sequence[Receipt]


@dataclass(frozen=True)
class Waiting:
    """What somebody has to look after."""

    in_hand: int
    in_hand_total: Decimal
    unidentified: int
    unidentified_total: Decimal
    to_cancel: int


def with_receipts(
    uow: SocietyUnitOfWork, payments: Collection[IncomingPayment]
) -> list[PaymentShown]:
    found: dict[uuid.UUID, list[Receipt]] = defaultdict(list)
    for receipt in uow.session.scalars(
        select(Receipt)
        .where(
            Receipt.society_id == uow.society_id,
            Receipt.payment_id.in_({one.id for one in payments}),
        )
        .order_by(Receipt.serial)
    ):
        found[receipt.payment_id].append(receipt)
    return [PaymentShown(one, found[one.id]) for one in payments]


def days_at_bank(
    uow: SocietyUnitOfWork, payment_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, date]:
    """When the bank had the money, for payments that are matched to a statement. What it gave
    back later, such as a returned cheque, is another line."""
    bank, books = aliased(MatchLine), aliased(MatchLine)
    rows = uow.session.execute(
        select(books.payment_id, func.max(bank.dated_on).label("day"))
        .join(bank, (bank.society_id == books.society_id) & (bank.match_id == books.match_id))
        .where(
            books.society_id == uow.society_id,
            books.payment_id.in_(payment_ids),
            books.undone_at.is_(None),
            books.amount > 0,
            bank.undone_at.is_(None),
            bank.statement_line_id.is_not(None),
        )
        .group_by(books.payment_id)
    )
    return {row.payment_id: row.day for row in rows}


def list_payments(
    uow: SocietyUnitOfWork,
    *,
    show: Show = "all",
    search: str | None = None,
    account_id: uuid.UUID | None = None,
    cursor: str | None = None,
    limit: int = 50,
) -> Page[PaymentShown]:
    """The latest first."""
    uow.authorise(READ)
    query = select(IncomingPayment).where(IncomingPayment.society_id == uow.society_id)
    if show == "to_cancel":
        query = query.where(
            IncomingPayment.cancel_asked_at.is_not(None), IncomingPayment.status != "cancelled"
        )
    elif show != "all":
        query = query.where(IncomingPayment.status == show)
    if search:
        text = contains(search)
        of_receipt = select(Receipt.payment_id).where(
            Receipt.society_id == uow.society_id,
            or_(Receipt.number.ilike(text), Receipt.flat.ilike(text), Receipt.member.ilike(text)),
        )
        query = query.where(
            or_(
                IncomingPayment.payer.ilike(text),
                IncomingPayment.reference.ilike(text),
                IncomingPayment.id.in_(of_receipt),
            )
        )
    if account_id:
        query = query.where(
            IncomingPayment.id.in_(
                select(Receipt.payment_id).where(
                    Receipt.society_id == uow.society_id, Receipt.account_id == account_id
                )
            )
        )
    if cursor:
        query = query.where(IncomingPayment.id < id_from_cursor(cursor))
    rows = uow.session.scalars(query.order_by(IncomingPayment.id.desc()).limit(limit + 1)).all()
    shown = rows[:limit]
    more = encode_cursor(shown[-1].id) if len(rows) > limit else None
    return Page(with_receipts(uow, shown), more)


def what_waits(uow: SocietyUnitOfWork) -> Waiting:
    uow.authorise(READ)
    totals = {
        row.status: (row.number, row.amount)
        for row in uow.session.execute(
            select(
                IncomingPayment.status,
                func.count().label("number"),
                func.sum(IncomingPayment.amount).label("amount"),
            )
            .where(
                IncomingPayment.society_id == uow.society_id,
                IncomingPayment.status.in_(("in_hand", "unidentified")),
            )
            .group_by(IncomingPayment.status)
        )
    }
    to_cancel = uow.session.scalar(
        select(func.count()).where(
            IncomingPayment.society_id == uow.society_id,
            IncomingPayment.cancel_asked_at.is_not(None),
            IncomingPayment.status != "cancelled",
        )
    )
    return Waiting(
        *totals.get("in_hand", (0, ZERO)), *totals.get("unidentified", (0, ZERO)), to_cancel or 0
    )


def read_payment(uow: SocietyUnitOfWork, payment_id: uuid.UUID) -> PaymentShown:
    uow.authorise(READ)
    return with_receipts(uow, [get_row(uow, IncomingPayment, payment_id)])[0]


@dataclass(frozen=True)
class ReceiptShown:
    receipt: Receipt
    payment: IncomingPayment


def read_receipt(uow: SocietyUnitOfWork, receipt_id: uuid.UUID) -> ReceiptShown:
    uow.authorise(READ)
    return _receipt(uow, receipt_id)


def _receipt(uow: SocietyUnitOfWork, receipt_id: uuid.UUID) -> ReceiptShown:
    receipt = get_row(uow, Receipt, receipt_id)
    return ReceiptShown(receipt, get_row(uow, IncomingPayment, receipt.payment_id))


def my_receipts(
    uow: SocietyUnitOfWork, cursor: str | None = None, limit: int = 50
) -> Page[ReceiptShown]:
    uow.authorise(READ_OWN)
    query = (
        select(Receipt, IncomingPayment)
        .join(
            IncomingPayment,
            (IncomingPayment.society_id == Receipt.society_id)
            & (IncomingPayment.id == Receipt.payment_id),
        )
        .where(Receipt.society_id == uow.society_id, Receipt.account_id.in_(my_account_ids(uow)))
    )
    if cursor:
        query = query.where(Receipt.id < id_from_cursor(cursor))
    rows = [
        ReceiptShown(receipt, payment)
        for receipt, payment in uow.session.execute(
            query.order_by(Receipt.id.desc()).limit(limit + 1)
        )
    ]
    shown = rows[:limit]
    return Page(shown, encode_cursor(shown[-1].receipt.id) if len(rows) > limit else None)


def my_receipt(uow: SocietyUnitOfWork, receipt_id: uuid.UUID) -> ReceiptShown:
    uow.authorise(READ_OWN)
    found = _receipt(uow, receipt_id)
    if found.receipt.account_id not in my_account_ids(uow):
        raise NotFound
    return found
