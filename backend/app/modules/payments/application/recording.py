"""Money that comes in outside the app: cash, cheques and bank transfers.

The money, its receipts, what they settle and the entry are written together. A cheque counts from
the day it was received, and is taken back if the bank returns it.
"""

import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid
from app.core.records import created, get_row
from app.modules.accounting.public import (
    ZERO,
    Books,
    DocumentKind,
    EntryType,
    Line,
    Posting,
    SecondPersonNeeded,
    SystemKey,
    add_months,
    first_open_day,
    number_document,
    post,
)
from app.modules.audit.public import Change, record_audit
from app.modules.billing.public import (
    CreditPlan,
    CreditSource,
    account_of_flat,
    charge_for_bounce,
    finish_undoing,
    lock_accounts,
    logins_of_accounts,
    plan_receipts,
    prepare_undoing,
    record_credit,
    settle_up,
    show_accounts,
)
from app.modules.identity.public import require_recent_second_factor
from app.modules.notifications.public import NewMessage, tell_members, withdraw_messages
from app.modules.payments.domain.matching import reference_key
from app.modules.payments.infrastructure.tables import IncomingPayment, Receipt
from app.shared.dates import india_date
from app.shared.identifiers import new_id
from app.shared.wording import rupees

READ = "payments.receipt.read"
RECORD = "payments.receipt.record"
CONFIRM = "payments.deposit.confirm"
APPROVE_CANCELLATION = "payments.cancellation.approve"

SOURCE = "receipt"
# What a message about a receipt names, so that the app can open it.
RECEIPT = "payments.receipt"
METHODS = {"cash": "Cash", "cheque": "Cheque", "bank_transfer": "Bank transfer"}
UNTIL_CLEARED = "This receipt counts once the bank has the money of the cheque."
# A cheque can be paid in for three months.
CHEQUE_MONTHS = 3
_MONEY_KIND = {"cash": "cash", "bank_transfer": "bank"}


class LooksRecorded(Conflict):
    code = "payments.looks_recorded"
    title = "A payment with this number was recorded already"


class PaymentNotOpen(Conflict):
    code = "payments.not_in_this_state"
    title = "This payment is no longer in a state that allows this"


@dataclass(frozen=True)
class Share:
    """What part of a payment is for whom: an account, or whoever owns a flat."""

    amount: Decimal
    account_id: uuid.UUID | None = None
    unit_id: uuid.UUID | None = None


@dataclass(frozen=True)
class NewPayment:
    method: str
    amount: Decimal
    received_on: date
    # Empty: nobody knows yet whose it is.
    shares: Sequence[Share]
    # Of a bank transfer, when the bank had it. Otherwise the same as `received_on`.
    paid_on: date | None = None
    payer: str | None = None
    reference: str | None = None
    bank_name: str | None = None
    cheque_date: date | None = None
    money_account_id: uuid.UUID | None = None
    note: str | None = None
    # Somebody has seen that the number was used before.
    not_the_same: bool = False


def _refuse(field: str, code: str, message: str) -> Invalid:
    return Invalid(fields=[FieldError(field, code, message)])


def _check(clock: Clock, books: Books, new: NewPayment) -> None:
    problems: list[FieldError] = []

    def refuse(field: str, code: str, message: str) -> None:
        problems.append(FieldError(f"body.{field}", code, message))

    today = india_date(clock.now())
    if new.received_on > today:
        refuse("received_on", "in_future", "Not after today")
    if new.paid_on is not None and new.paid_on > new.received_on:
        refuse("paid_on", "after_received", "Not after it was received")
    if new.amount <= 0:
        refuse("amount", "amount_needed", "Enter an amount")
    if new.shares and sum((one.amount for one in new.shares), ZERO) != new.amount:
        refuse("shares", "does_not_add_up", "The parts must add up to the amount")
    if not new.shares and new.method != "bank_transfer":
        refuse("shares", "payer_needed", "Choose who this is for")
    if new.method != "cash" and not reference_key(new.reference or ""):
        refuse("reference", "reference_needed", "Enter the number")
    if new.method == "cheque":
        if new.cheque_date is None:
            refuse("cheque_date", "date_needed", "Enter the date on the cheque")
        elif new.cheque_date > new.received_on:
            refuse("cheque_date", "post_dated", "Record it on the day that is written on it")
        elif new.received_on > _valid_until(new.cheque_date):
            refuse("cheque_date", "too_old", "The bank no longer accepts this cheque")
        if new.money_account_id is not None:
            refuse("money_account_id", "not_yet", "Choose the bank when it has cleared")
    else:
        if new.cheque_date is not None:
            refuse("cheque_date", "only_cheques", "Only for a cheque")
        _check_money_account(books, new.money_account_id, _MONEY_KIND[new.method], problems)
    if problems:
        raise Invalid(fields=problems)


def _valid_until(cheque_date: date) -> date:
    """The same day three months later, or the last of a shorter month."""
    month = add_months(cheque_date, CHEQUE_MONTHS)
    last = add_months(month, 1) - timedelta(days=1)
    return min(month + timedelta(days=cheque_date.day - 1), last)


def _check_money_account(
    books: Books, account_id: uuid.UUID | None, kind: str, problems: list[FieldError]
) -> None:
    account = books.accounts.get(account_id) if account_id else None
    if account is None or account.money != kind or not account.active:
        message = "Choose an account of the society for this kind of money"
        problems.append(FieldError("body.money_account_id", "wrong_account", message))


def record_payment(uow: SocietyUnitOfWork, clock: Clock, new: NewPayment) -> IncomingPayment:
    uow.authorise(RECORD)
    books = Books(uow)
    _check(clock, books, new)
    if new.reference:
        _refuse_repeated(uow, new)
    paid_on = new.paid_on if new.method == "bank_transfer" and new.paid_on else new.received_on
    day = _entry_day(uow, clock, paid_on)
    plans = _plan(uow, clock, new.shares, paid_on, day)
    funds = _by_fund(books, plans) if plans else {books.general.id: new.amount}
    money = new.money_account_id or books.system[SystemKey.CHEQUES_IN_HAND].id
    payment_id = new_id()
    if plans:
        credit = [line for plan in plans for line in plan.lines(books)]
    else:
        unidentified = books.system[SystemKey.UNIDENTIFIED_RECEIPTS].id
        credit = [Line(unidentified, books.general.id, credit=new.amount)]
    entry = post(
        uow,
        clock,
        Posting(
            entry_type=EntryType.ORDINARY,
            entry_date=day,
            narration=_narration(new.method),
            lines=[*(Line(money, fund, debit=amount) for fund, amount in funds.items()), *credit],
            source_type="payments.incoming_payment",
            source_id=payment_id,
            purpose="receive",
            prepared_by=None,
            reference=new.reference,
        ),
    )
    status = "in_hand" if new.method == "cheque" else "received" if plans else "unidentified"
    payment = IncomingPayment(
        **{**created(uow, clock), "id": payment_id},
        method=new.method,
        amount=new.amount,
        payer=new.payer,
        reference=new.reference,
        reference_key=reference_key(new.reference) if new.reference else None,
        bank_name=new.bank_name,
        cheque_date=new.cheque_date,
        note=new.note,
        money_account_id=new.money_account_id,
        funds={str(fund): f"{amount:.2f}" for fund, amount in funds.items()},
        paid_on=paid_on,
        received_on=new.received_on,
        entered_on=day,
        entry_id=entry.id,
        status=status,
    )
    uow.session.add(payment)
    uow.session.flush()
    _give_receipts(uow, clock, books, payment, plans, day, entry.id)
    _audit(uow, clock, "recorded", payment)
    return payment


def _narration(method: str) -> str:
    return {
        "cash": "Cash received",
        "cheque": "Cheque received",
        "bank_transfer": "Bank transfer received",
    }[method]


def _entry_day(uow: SocietyUnitOfWork, clock: Clock, day: date) -> date:
    """The day itself. If its month is closed, the first day that is open, which has begun."""
    found = first_open_day(uow, day)
    if found > max(day, india_date(clock.now())):
        raise _refuse("body.received_on", "month_closed", "This month is closed")
    return found


def _refuse_repeated(uow: SocietyUnitOfWork, new: NewPayment) -> None:
    """The same cheque or transfer is often entered by two people, or twice from a statement."""
    key = reference_key(new.reference or "")
    uow.lock(f"payment:{key}")
    if new.not_the_same:
        return
    before = uow.session.scalar(
        select(IncomingPayment.id)
        .where(
            IncomingPayment.society_id == uow.society_id,
            IncomingPayment.reference_key == key,
            IncomingPayment.method == new.method,
            IncomingPayment.status.not_in(("bounced", "cancelled")),
        )
        .limit(1)
    )
    if before is not None:
        raise LooksRecorded


def _plan(
    uow: SocietyUnitOfWork, clock: Clock, shares: Sequence[Share], owned_on: date, day: date
) -> list[CreditPlan]:
    amounts: dict[uuid.UUID, Decimal] = {}
    for number, share in enumerate(shares):
        field = f"body.shares.{number}"
        account_id = share.account_id
        if (account_id is None) == (share.unit_id is None):
            raise _refuse(field, "one_of_two", "Choose either an account or a flat")
        if share.unit_id is not None:
            account_id = account_of_flat(uow, clock, share.unit_id, owned_on)
        if account_id is None:
            raise _refuse(field, "no_owner", "Nobody is entered as the owner of this flat")
        if share.amount <= 0 or account_id in amounts:
            raise _refuse(field, "once_each", "Enter one amount for each member")
        amounts[account_id] = share.amount
    return plan_receipts(uow, amounts, day)


def _by_fund(books: Books, plans: Sequence[CreditPlan]) -> dict[uuid.UUID, Decimal]:
    found: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for plan in plans:
        for line in plan.lines(books):
            found[line.fund_id] += line.credit
    return dict(found)


def _give_receipts(
    uow: SocietyUnitOfWork,
    clock: Clock,
    books: Books,
    payment: IncomingPayment,
    plans: Sequence[CreditPlan],
    day: date,
    entry_id: uuid.UUID,
) -> None:
    accounts = {
        one.account.id: one for one in show_accounts(uow, {plan.account_id for plan in plans})
    }
    for plan in plans:
        shown = accounts[plan.account_id]
        number = number_document(uow, DocumentKind.RECEIPT, day)
        receipt = Receipt(
            id=new_id(),
            society_id=uow.society_id,
            payment_id=payment.id,
            account_id=plan.account_id,
            year_id=number.year_id,
            serial=number.serial,
            number=number.text,
            receipt_date=day,
            amount=plan.amount,
            advance=plan.left,
            flat=shown.flat,
            member=shown.party,
            entry_id=entry_id,
            created_at=clock.now(),
        )
        uow.session.add(receipt)
        uow.session.flush()
        source = CreditSource(SOURCE, receipt.id, receipt.number, payment.paid_on, day)
        record_credit(uow, clock, books, plan, source, entry_id)
    if plans:
        settle_up(uow, clock, accounts.keys(), day)
        _tell_owners(uow, clock, payment)


def _tell_owners(uow: SocietyUnitOfWork, clock: Clock, payment: IncomingPayment) -> None:
    receipts = _receipts(uow, payment.id)
    logins = logins_of_accounts(uow, {one.account_id for one in receipts})
    for one in receipts:
        parts = [one.flat, METHODS[payment.method].lower(), one.number]
        what = ", ".join(part for part in parts if part) + "."
        if payment.status == "in_hand":
            what = f"{what} {UNTIL_CLEARED}"
        values = {"amount": rupees(one.amount), "what": what}
        new = NewMessage("payments.receipt_given", values, RECEIPT, one.id)
        tell_members(uow, clock, new, logins[one.account_id])


# Money that nobody recognised at first


def match_payment(
    uow: SocietyUnitOfWork, clock: Clock, payment_id: uuid.UUID, shares: Sequence[Share]
) -> IncomingPayment:
    uow.authorise(RECORD)
    books = Books(uow)
    payment = get_row(uow, IncomingPayment, payment_id)
    if not shares or sum((one.amount for one in shares), ZERO) != payment.amount:
        raise _refuse("body.shares", "does_not_add_up", "The parts must add up to the amount")
    day = _entry_day(uow, clock, payment.entered_on)
    plans = _plan(uow, clock, shares, payment.paid_on, day)
    payment = _open(uow, payment_id, "unidentified")
    unidentified = books.system[SystemKey.UNIDENTIFIED_RECEIPTS].id
    entry = post(
        uow,
        clock,
        Posting(
            entry_type=EntryType.ORDINARY,
            entry_date=day,
            narration="Unidentified receipt matched",
            lines=[
                Line(unidentified, books.general.id, debit=payment.amount),
                *(line for plan in plans for line in plan.lines(books)),
            ],
            source_type="payments.incoming_payment",
            source_id=payment.id,
            purpose="match",
            prepared_by=None,
            reference=payment.reference,
        ),
    )
    payment.status = "received"
    uow.session.flush()
    _give_receipts(uow, clock, books, payment, plans, day, entry.id)
    _audit(uow, clock, "matched", payment)
    return payment


# Cheques


def clear_cheque(
    uow: SocietyUnitOfWork,
    clock: Clock,
    payment_id: uuid.UUID,
    on: date,
    bank_account_id: uuid.UUID,
) -> IncomingPayment:
    """The bank has the money. Whoever took the cheque does not confirm this."""
    uow.authorise(CONFIRM)
    books = Books(uow)
    payment = _open(uow, payment_id, "in_hand")
    if payment.cancel_asked_at is not None:
        raise PaymentNotOpen
    if payment.created_by == uow.context.actor.user_id:
        raise SecondPersonNeeded
    _check_day(clock, on, payment)
    problems: list[FieldError] = []
    _check_money_account(books, bank_account_id, "bank", problems)
    if problems:
        raise Invalid(fields=problems)
    in_hand = books.system[SystemKey.CHEQUES_IN_HAND].id
    post(
        uow,
        clock,
        Posting(
            entry_type=EntryType.ORDINARY,
            entry_date=_entry_day(uow, clock, max(on, payment.entered_on)),
            narration="Cheque cleared",
            lines=[
                line
                for fund, amount in _funds(payment).items()
                for line in (
                    Line(bank_account_id, fund, debit=amount),
                    Line(in_hand, fund, credit=amount),
                )
            ],
            source_type="payments.incoming_payment",
            source_id=payment.id,
            purpose="clear",
            prepared_by=payment.created_by,
            reference=payment.reference,
        ),
    )
    payment.status, payment.money_account_id = "cleared", bank_account_id
    payment.cleared_on, payment.cleared_by = on, uow.context.actor.user_id
    uow.session.flush()
    _audit(uow, clock, "cleared", payment)
    return payment


@dataclass(frozen=True)
class Bounce:
    on: date
    reason: str
    # Whether the member pays the society's charge for it.
    charge: bool = True


def bounce_cheque(
    uow: SocietyUnitOfWork, clock: Clock, payment_id: uuid.UUID, bounce: Bounce
) -> IncomingPayment:
    """The dues are open again, as if the cheque had never come. Also after it had cleared."""
    uow.authorise(CONFIRM)
    payment = _hold(uow, payment_id, "in_hand", "cleared")
    _check_day(clock, bounce.on, payment)
    if payment.cancel_asked_at is not None:
        raise PaymentNotOpen
    payment.bounced_on, payment.bounce_reason = bounce.on, bounce.reason
    day = _take_back(uow, clock, payment, bounce.on, "bounced", bounce.reason, None)
    if bounce.charge:
        # Once for the cheque, on the first of its accounts.
        first = _receipts(uow, payment.id)[0]
        charge_for_bounce(uow, clock, first.account_id, payment.reference or "", day)
    _audit(uow, clock, "bounced", payment, bounce.reason)
    return payment


# What was recorded by mistake


def ask_to_cancel(
    uow: SocietyUnitOfWork, clock: Clock, payment_id: uuid.UUID, reason: str
) -> IncomingPayment:
    uow.authorise(RECORD)
    payment = _open(uow, payment_id, "received", "unidentified", "in_hand")
    if payment.cancel_asked_at is not None:
        raise PaymentNotOpen
    payment.cancel_asked_at, payment.cancel_reason = clock.now(), reason
    payment.cancel_asked_by = uow.context.actor.user_id
    uow.session.flush()
    _audit(uow, clock, "cancellation_asked", payment, reason)
    return payment


def approve_cancellation(
    uow: SocietyUnitOfWork, clock: Clock, payment_id: uuid.UUID
) -> IncomingPayment:
    """The receipt keeps its number, and says that it was cancelled."""
    uow.authorise(APPROVE_CANCELLATION)
    require_recent_second_factor(uow, clock)
    payment = _hold(uow, payment_id, "received", "unidentified", "in_hand")
    _require_asked(uow, payment)
    today = india_date(clock.now())
    payment.cancelled_on, payment.cancelled_by = today, uow.context.actor.user_id
    _take_back(
        uow, clock, payment, payment.entered_on, "cancelled", payment.cancel_reason,
        payment.cancel_asked_by,
    )  # fmt: skip
    _audit(uow, clock, "cancelled", payment, payment.cancel_reason)
    return payment


def refuse_cancellation(
    uow: SocietyUnitOfWork, clock: Clock, payment_id: uuid.UUID, reason: str
) -> IncomingPayment:
    uow.authorise(APPROVE_CANCELLATION)
    payment = _open(uow, payment_id, "received", "unidentified", "in_hand")
    _require_asked(uow, payment)
    payment.cancel_asked_at = payment.cancel_asked_by = payment.cancel_reason = None
    uow.session.flush()
    _audit(uow, clock, "cancellation_refused", payment, reason)
    return payment


def _require_asked(uow: SocietyUnitOfWork, payment: IncomingPayment) -> None:
    if payment.cancel_asked_at is None:
        raise PaymentNotOpen
    if payment.cancel_asked_by == uow.context.actor.user_id:
        raise SecondPersonNeeded


# Shared


def _take_back(
    uow: SocietyUnitOfWork,
    clock: Clock,
    payment: IncomingPayment,
    on: date,
    status: str,
    reason: str | None,
    prepared_by: uuid.UUID | None,
) -> date:
    """The caller holds the accounts. Returns the date of the entry."""
    books = Books(uow)
    day = _entry_day(uow, clock, max(on, payment.entered_on))
    receipts = _receipts(uow, payment.id)
    undoing = prepare_undoing(uow, clock, SOURCE, [one.id for one in receipts], day)
    lines = list(undoing.lines)
    if not receipts:
        unidentified = books.system[SystemKey.UNIDENTIFIED_RECEIPTS].id
        lines.append(Line(unidentified, books.general.id, debit=payment.amount))
    money = payment.money_account_id or books.system[SystemKey.CHEQUES_IN_HAND].id
    lines += [Line(money, fund, credit=amount) for fund, amount in _funds(payment).items()]
    entry = post(
        uow,
        clock,
        Posting(
            entry_type=EntryType.ORDINARY,
            entry_date=day,
            narration="Cheque returned" if status == "bounced" else "Receipt cancelled",
            lines=lines,
            source_type="payments.incoming_payment",
            source_id=payment.id,
            purpose=status,
            prepared_by=prepared_by,
            reference=payment.reference,
            reason=reason,
        ),
    )
    finish_undoing(uow, clock, undoing, day, entry.id)
    payment.status = status
    uow.session.flush()
    for one in receipts:
        withdraw_messages(uow, clock, RECEIPT, one.id)
    if receipts:
        settle_up(uow, clock, {one.account_id for one in receipts}, day)
    return day


def _funds(payment: IncomingPayment) -> Mapping[uuid.UUID, Decimal]:
    return {uuid.UUID(fund): Decimal(amount) for fund, amount in payment.funds.items()}


def _receipts(uow: SocietyUnitOfWork, payment_id: uuid.UUID) -> Sequence[Receipt]:
    return uow.session.scalars(
        select(Receipt)
        .where(Receipt.society_id == uow.society_id, Receipt.payment_id == payment_id)
        .order_by(Receipt.serial)
    ).all()


def _hold(uow: SocietyUnitOfWork, payment_id: uuid.UUID, *statuses: str) -> IncomingPayment:
    """The accounts first, like everywhere else."""
    get_row(uow, IncomingPayment, payment_id)
    accounts = {one.account_id for one in _receipts(uow, payment_id)}
    lock_accounts(uow, accounts)
    payment = _open(uow, payment_id, *statuses)
    if {one.account_id for one in _receipts(uow, payment_id)} != accounts:
        # Matched by somebody else a moment ago.
        raise PaymentNotOpen
    return payment


def _open(uow: SocietyUnitOfWork, payment_id: uuid.UUID, *statuses: str) -> IncomingPayment:
    payment = get_row(uow, IncomingPayment, payment_id, lock=True)
    if payment.status not in statuses:
        raise PaymentNotOpen
    return payment


def _check_day(clock: Clock, on: date, payment: IncomingPayment) -> None:
    if on > india_date(clock.now()):
        raise _refuse("body.on", "in_future", "Not after today")
    if on < (payment.cleared_on or payment.received_on):
        raise _refuse("body.on", "too_early", "Not before it was received or cleared")


def _audit(
    uow: SocietyUnitOfWork,
    clock: Clock,
    what: str,
    payment: IncomingPayment,
    reason: str | None = None,
) -> None:
    record_audit(
        uow,
        clock,
        action=f"payments.payment.{what}",
        object_type="payments.incoming_payment",
        object_id=payment.id,
        changes={
            "method": Change(None, payment.method),
            "amount": Change(None, f"{payment.amount:.2f}"),
            "status": Change(None, payment.status),
        },
        reason=reason,
    )
