"""What people see of their own dues. An account is theirs while they own the flat, or if they were
the last owners on it. A co-owner who has left no longer sees what the others are billed."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select

from app.core.database import SocietyUnitOfWork
from app.core.errors import NotFound
from app.core.records import get_row
from app.modules.billing.application.accounts import AccountDetail, account_detail, show_accounts
from app.modules.billing.application.common import READ_OWN
from app.modules.billing.application.statements import (
    InvoiceDetail,
    InvoiceShown,
    NoteDetail,
    Statement,
    invoice_detail,
    note_detail,
    statement_of,
    with_state,
)
from app.modules.billing.infrastructure.tables import (
    AccountTenure,
    Invoice,
    Note,
    ReceivableAccount,
)
from app.modules.people.public import my_party_ids
from app.modules.property.public import Tenure, tenures_by_id, tenures_of


def my_account_ids(uow: SocietyUnitOfWork) -> set[uuid.UUID]:
    """The caller has checked its permission."""
    mine = set(my_party_ids(uow))
    if not mine:
        return set()
    tenures = {one.id for one in tenures_of(uow, mine)}
    accounts = set(
        uow.session.scalars(
            select(AccountTenure.account_id).where(
                AccountTenure.society_id == uow.society_id, AccountTenure.tenure_id.in_(tenures)
            )
        )
    )
    links = uow.session.execute(
        select(AccountTenure.account_id, AccountTenure.tenure_id).where(
            AccountTenure.society_id == uow.society_id, AccountTenure.account_id.in_(accounts)
        )
    ).all()
    known = tenures_by_id(uow, {link.tenure_id for link in links})
    latest: dict[uuid.UUID, Tenure] = {}
    for link in links:
        tenure, before = known[link.tenure_id], latest.get(link.account_id)
        if before is None or (tenure.since or date.min) >= (before.since or date.min):
            latest[link.account_id] = tenure
    # From the old books, and not billed since.
    unlinked = uow.session.scalars(
        select(ReceivableAccount.id).where(
            ReceivableAccount.society_id == uow.society_id,
            ReceivableAccount.party_id.in_(mine),
            ReceivableAccount.id.not_in(
                select(AccountTenure.account_id).where(AccountTenure.society_id == uow.society_id)
            ),
        )
    )
    return {account for account, one in latest.items() if one.owners & mine} | set(unlinked)


@dataclass(frozen=True)
class MyAccount:
    detail: AccountDetail
    # The latest first.
    invoices: Sequence[InvoiceShown]


def my_dues(uow: SocietyUnitOfWork) -> list[MyAccount]:
    uow.authorise(READ_OWN)
    found = []
    for shown in show_accounts(uow, my_account_ids(uow)):
        invoices = uow.session.scalars(
            select(Invoice)
            .where(Invoice.society_id == uow.society_id, Invoice.account_id == shown.account.id)
            .order_by(Invoice.bill_date.desc(), Invoice.id.desc())
            .limit(24)
        ).all()
        found.append(MyAccount(account_detail(uow, shown.account.id), with_state(uow, invoices)))
    return found


def my_statement(
    uow: SocietyUnitOfWork, account_id: uuid.UUID, start: date, end: date
) -> Statement:
    uow.authorise(READ_OWN)
    return statement_of(uow, _mine(uow, account_id), start, end)


def my_invoice(uow: SocietyUnitOfWork, invoice_id: uuid.UUID) -> InvoiceDetail:
    uow.authorise(READ_OWN)
    invoice = get_row(uow, Invoice, invoice_id)
    _mine(uow, invoice.account_id)
    return invoice_detail(uow, invoice)


def my_note(uow: SocietyUnitOfWork, note_id: uuid.UUID) -> NoteDetail:
    uow.authorise(READ_OWN)
    note = get_row(uow, Note, note_id)
    _mine(uow, note.account_id)
    return note_detail(uow, note)


def _mine(uow: SocietyUnitOfWork, account_id: uuid.UUID) -> ReceivableAccount:
    if account_id not in my_account_ids(uow):
        raise NotFound
    return get_row(uow, ReceivableAccount, account_id)
