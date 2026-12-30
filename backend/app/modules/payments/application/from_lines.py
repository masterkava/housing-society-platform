"""What the bank shows and the books do not have yet: money of a member, a cheque that has cleared,
and charges and interest. The line belongs to the new entry from the beginning."""

import uuid
from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict
from app.core.records import get_row
from app.modules.accounting.public import (
    AccountType,
    Books,
    EntryType,
    Line,
    VoucherDetails,
    first_open_day,
    save_voucher,
    submit_voucher,
    voucher_states,
)
from app.modules.payments.application.bank_accounts import (
    PREPARE,
    AlreadyMatched,
    audit,
    hold,
    open_items,
    open_lines,
    refuse,
)
from app.modules.payments.application.matching import (
    PAYMENT,
    suggestions_for,
    write_match,
)
from app.modules.payments.application.recording import (
    CONFIRM,
    RECORD,
    NewPayment,
    Share,
    clear_cheque,
    record_payment,
)
from app.modules.payments.infrastructure.bank_tables import (
    BankAccount,
    LineVoucher,
    StatementLine,
)
from app.modules.payments.infrastructure.tables import IncomingPayment
from app.shared.identifiers import new_id


class MayBeThere(Conflict):
    code = "payments.may_be_recorded"
    title = "The books already have something that fits this line"


def _open_line(uow: SocietyUnitOfWork, line_id: uuid.UUID) -> tuple[BankAccount, StatementLine]:
    account = hold(uow, get_row(uow, StatementLine, line_id).bank_account_id)
    line = next((one for one in open_lines(uow, account.id) if one.id == line_id), None)
    if line is None:
        raise AlreadyMatched
    return account, line


def _belongs_to(
    uow: SocietyUnitOfWork,
    clock: Clock,
    account: BankAccount,
    line: StatementLine,
    payment: IncomingPayment,
) -> None:
    item = next(
        one
        for one in open_items(uow, account)
        if (one.source_type, one.source_id, one.amount) == (PAYMENT, payment.id, line.amount)
    )
    match = write_match(uow, clock, account, "recorded", [line], [item])
    audit(uow, clock, "bank_match.made", match, {"payment": str(payment.id)})


def record_from_line(
    uow: SocietyUnitOfWork,
    clock: Clock,
    line_id: uuid.UUID,
    shares: Sequence[Share],
    payer: str | None,
    note: str | None,
    *,
    not_the_same: bool,
) -> IncomingPayment:
    """Money of a member that nobody has entered. Amount, day and number are the bank's."""
    uow.authorise(RECORD)
    account, line = _open_line(uow, line_id)
    if line.amount <= 0:
        raise refuse("body.shares", "money_went_out", "This money went out")
    if not not_the_same and suggestions_for(uow, account, line.id):
        raise MayBeThere
    payment = record_payment(
        uow,
        clock,
        NewPayment(
            "bank_transfer",
            line.amount,
            line.booked_on,
            shares,
            paid_on=line.booked_on,
            payer=payer,
            reference=(line.reference or line.description or "bank")[:40],
            money_account_id=account.ledger_account_id,
            note=note,
            not_the_same=not_the_same,
        ),
    )
    _belongs_to(uow, clock, account, line, payment)
    return payment


def clear_from_line(
    uow: SocietyUnitOfWork, clock: Clock, line_id: uuid.UUID, payment_id: uuid.UUID
) -> IncomingPayment:
    """The line shows that a cheque in hand has cleared."""
    uow.authorise(CONFIRM)
    account, line = _open_line(uow, line_id)
    if get_row(uow, IncomingPayment, payment_id).amount != line.amount:
        raise refuse("body.payment_id", "other_amount", "The amount is another one")
    payment = clear_cheque(uow, clock, payment_id, line.booked_on, account.ledger_account_id)
    _belongs_to(uow, clock, account, line, payment)
    return payment


def propose_vouchers(
    uow: SocietyUnitOfWork,
    clock: Clock,
    account_id: uuid.UUID,
    line_ids: Sequence[uuid.UUID],
    other_account_id: uuid.UUID,
    narration: str,
) -> int:
    """One voucher for each line, handed in for the second person. It is matched once posted."""
    uow.authorise(PREPARE)
    account = hold(uow, account_id)
    books = Books(uow)
    other = books.accounts.get(other_account_id)
    if (
        other is None
        or not other.active
        or other.heading
        or other.control is not None
        or other.type not in (AccountType.INCOME, AccountType.EXPENSE)
    ):
        raise refuse("body.account_id", "income_or_expense", "Choose an income or expense account")
    lines = {one.id: one for one in open_lines(uow, account.id)}
    wanted = set(line_ids)
    if not wanted <= lines.keys() or _has_voucher(uow, wanted):
        raise AlreadyMatched
    general = books.general.id
    for line in (one for key, one in lines.items() if key in wanted):
        size, zero = abs(line.amount), Decimal("0.00")
        into = line.amount > 0
        voucher = save_voucher(
            uow,
            clock,
            VoucherDetails(
                EntryType.ORDINARY,
                # As with receipts: a month that is closed already gets nothing more.
                first_open_day(uow, line.booked_on),
                narration,
                line.reference,
                None,
                [
                    Line(
                        account.ledger_account_id,
                        general,
                        debit=size if into else zero,
                        credit=zero if into else size,
                    ),
                    Line(
                        other.id,
                        general,
                        debit=zero if into else size,
                        credit=size if into else zero,
                    ),
                ],
            ),
        )
        submit_voucher(uow, clock, voucher.id)
        uow.session.add(
            LineVoucher(
                id=new_id(),
                society_id=uow.society_id,
                statement_line_id=line.id,
                voucher_id=voucher.id,
                created_at=clock.now(),
            )
        )
    uow.session.flush()
    return len(wanted)


def _has_voucher(uow: SocietyUnitOfWork, line_ids: set[uuid.UUID]) -> bool:
    vouchers = uow.session.scalars(
        select(LineVoucher.voucher_id).where(
            LineVoucher.society_id == uow.society_id, LineVoucher.statement_line_id.in_(line_ids)
        )
    ).all()
    return any(state != "withdrawn" for state in voucher_states(uow, vouchers).values())
