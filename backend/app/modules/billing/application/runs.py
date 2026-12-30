"""Bills for all flats at once: worked out, checked, approved by another person, and issued.

Issuing goes on in the background, some flats in each transaction. Every bill commits together with
its entry, so an interrupted run goes on where it stopped (FINANCIAL_ARCHITECTURE.md section 7.2).
"""

import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import Text, and_, cast, func, select
from sqlalchemy.dialects.postgresql import Range, distinct_on

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, DomainError
from app.core.events import EventPayload, Queue, Received, SocietyEvent, publish
from app.core.logging import get_logger
from app.core.records import created, get_row, touch
from app.modules.accounting.public import (
    ZERO,
    Books,
    PeriodNotOpen,
    PeriodStatus,
    SecondPersonNeeded,
    add_months,
    find_period,
)
from app.modules.billing.application.common import (
    APPROVE_RUN,
    INVOICE,
    PREPARE_RUN,
    READ_ACCOUNTS,
    audit,
    refuse,
    today,
)
from app.modules.billing.application.documents import NewBill, Part, issue_bill, tax_due
from app.modules.billing.application.interest_due import recount_all
from app.modules.billing.application.members import accounts_on
from app.modules.billing.application.owed import lock_accounts
from app.modules.billing.application.own import logins_of_accounts
from app.modules.billing.application.papers import NAMES
from app.modules.billing.application.settings import (
    Policies,
    account_of,
    prices_on,
    work_out,
)
from app.modules.billing.domain.charges import Charge
from app.modules.billing.infrastructure.tables import (
    BilledPeriod,
    BillRun,
    BillRunItem,
    ChargeHead,
    Invoice,
    InvoiceLine,
    Policy,
    ReceivableAccount,
)
from app.modules.identity.public import require_recent_second_factor
from app.modules.notifications.public import NewMessage, tell_members
from app.modules.people.public import known_parties
from app.modules.society.public import known_units
from app.shared.identifiers import new_id
from app.shared.wording import day_name, rupees, span_name

log = get_logger(__name__)

# Bills in one transaction. It is short, so that receipts do not wait for a whole run.
BATCH = 25
# Bills are printed and sent before the day that they carry.
MOST_DAYS_AHEAD = timedelta(days=31)


class BillBatchDue(EventPayload):
    run_id: uuid.UUID


BILL_BATCH_DUE = SocietyEvent("billing.bill_batch_due.v1", BillBatchDue, Queue.BULK)


class RunNotOpen(Conflict):
    code = "billing.run_not_open"
    title = "These bills are no longer in a state that allows this"


class AnotherRunOpen(Conflict):
    code = "billing.another_run_open"
    title = "Finish the bills that somebody has begun first"


class RunHasProblems(Conflict):
    code = "billing.run_has_problems"
    title = "Some flats cannot be billed yet"


class NothingToBill(Conflict):
    code = "billing.nothing_to_bill"
    title = "There is nothing to bill"


@dataclass(frozen=True)
class RunDetails:
    kind: str
    starts_on: date
    # As the society bills, if left out.
    months: int | None
    bill_date: date
    due_on: date | None
    # Empty: every charge.
    head_ids: Sequence[uuid.UUID]
    left_out: Sequence[uuid.UUID]
    reason: str | None


# Preparing


def prepare_run(uow: SocietyUnitOfWork, clock: Clock, new: RunDetails) -> BillRun:
    uow.authorise(PREPARE_RUN)
    uow.lock("billing-run")
    Books(uow)
    policy = Policies(uow).on(new.bill_date)
    if uow.session.scalar(
        select(BillRun.id).where(
            BillRun.society_id == uow.society_id,
            BillRun.status.in_(("draft", "submitted", "issuing")),
        )
    ):
        raise AnotherRunOpen
    if new.starts_on.day != 1:
        raise refuse("body.starts_on", "first_of_month", "Choose the first day of a month")
    run = BillRun(
        **created(uow, clock),
        kind=new.kind,
        starts_on=new.starts_on,
        months=new.months or policy.months,
        status="draft",
        attempt=1,
        **_choices(uow, clock, new, policy),
    )
    uow.session.add(run)
    uow.session.flush()
    _work_out(uow, clock, run, policy)
    _audit(uow, clock, "prepared", run)
    return run


def change_run(
    uow: SocietyUnitOfWork, clock: Clock, run_id: uuid.UUID, new: RunDetails, based_on: int
) -> BillRun:
    """Works everything out again. The kind and the months stay as they are."""
    uow.authorise(PREPARE_RUN)
    run = _open(uow, run_id, "draft")
    touch(uow, clock, run, based_on)
    policy = Policies(uow).on(new.bill_date)
    for name, value in _choices(uow, clock, new, policy).items():
        setattr(run, name, value)
    run.attempt += 1
    uow.session.flush()
    _work_out(uow, clock, run, policy)
    _audit(uow, clock, "changed", run)
    return run


def _choices(
    uow: SocietyUnitOfWork, clock: Clock, new: RunDetails, policy: Policy
) -> dict[str, object]:
    due_on = new.due_on or new.bill_date + timedelta(days=policy.due_days)
    if due_on < new.bill_date:
        raise refuse("body.due_on", "before_bill_date", "Choose a later day")
    if new.bill_date > today(clock) + MOST_DAYS_AHEAD:
        raise refuse("body.bill_date", "too_far_ahead", "Choose an earlier day")
    if new.kind == "supplementary" and not new.head_ids:
        raise refuse("body.head_ids", "choose_charges", "Choose what to bill")
    if new.kind == "supplementary" and not new.reason:
        raise refuse("body.reason", "reason_needed", "Say why")
    known = set(
        uow.session.scalars(
            select(ChargeHead.id).where(
                ChargeHead.society_id == uow.society_id, ChargeHead.id.in_(new.head_ids)
            )
        )
    )
    if not known.issuperset(new.head_ids):
        raise refuse("body.head_ids", "unknown_charge", "Choose a charge")
    if len(known_units(uow, set(new.left_out))) != len(set(new.left_out)):
        raise refuse("body.left_out", "unknown_flat", "Choose a flat")
    return {
        "bill_date": new.bill_date,
        "due_on": due_on,
        "head_ids": [str(one) for one in dict.fromkeys(new.head_ids)],
        "left_out": [str(one) for one in dict.fromkeys(new.left_out)],
        "reason": new.reason,
        "policy_id": policy.id,
    }


def _work_out(uow: SocietyUnitOfWork, clock: Clock, run: BillRun, policy: Policy) -> None:
    prices = prices_on(uow, run.starts_on)
    facts, charges = work_out(uow, prices, run.starts_on, run.months)
    chosen = [one for one in prices if not run.head_ids or str(one.head.id) in run.head_ids]
    regular = run.kind == "regular"
    claimed = _claimed(uow, run) if regular else set()
    accounts = accounts_on(uow, clock, run.starts_on)
    previous = _previous(uow, run)
    interest = (
        recount_all(
            uow,
            [one for one in accounts.values() if one.closed_to_bills_on is None],
            run.bill_date,
        )
        if regular
        else {}
    )
    items: list[BillRunItem] = []
    for unit in facts:
        lines: list[dict[str, Any]] = []
        problems: list[dict[str, str | None]] = []
        counted = ZERO
        for priced in chosen:
            charge = charges[priced.head.id].get(unit.id)
            if charge is None or (unit.id, priced.head.id) in claimed:
                continue
            if charge.problem:
                problems.append({"code": charge.problem, "charge": priced.head.name})
            elif charge.amount:
                lines.append(_line(priced.head, priced.policy_id, charge))
                counted += charge.amount if priced.head.counts_for_gst else ZERO
        if not lines and not problems:
            continue
        account = accounts.get(unit.id)
        if account is None:
            problems.append({"code": "no_owner", "charge": None})
        charged = sum((Decimal(line["amount"]) for line in lines), ZERO)
        overdue = interest.get(account.id) if account else None
        more = max(overdue.net, ZERO) if overdue else ZERO
        due = tax_due(uow, policy, unit.id, run.starts_on, run.months, counted)
        tax = due.amount if due else ZERO
        items.append(
            BillRunItem(
                id=new_id(),
                society_id=uow.society_id,
                run_id=run.id,
                attempt=run.attempt,
                position=len(items),
                unit_id=unit.id,
                account_id=account.id if account else None,
                lines=lines,
                charges=charged,
                interest=more,
                tax=tax,
                total=charged + more + tax,
                previous=previous.get(unit.id),
                problems=problems,
                created_at=clock.now(),
            )
        )
    uow.session.add_all(items)
    uow.session.flush()


def _line(head: ChargeHead, policy_id: uuid.UUID | None, charge: Charge) -> dict[str, Any]:
    return {
        "head_id": str(head.id),
        "policy_id": str(policy_id),
        "name": head.name,
        "amount": f"{charge.amount:.2f}",
        "inputs": dict(charge.inputs),
    }


def _claimed(uow: SocietyUnitOfWork, run: BillRun) -> set[tuple[uuid.UUID, uuid.UUID]]:
    """What was billed for these months already."""
    period = Range(run.starts_on, add_months(run.starts_on, run.months))
    return {
        (row.unit_id, row.head_id)
        for row in uow.session.execute(
            select(BilledPeriod.unit_id, BilledPeriod.head_id).where(
                BilledPeriod.society_id == uow.society_id,
                BilledPeriod.released_at.is_(None),
                BilledPeriod.period.overlaps(period),
            )
        )
    }


def _previous(uow: SocietyUnitOfWork, run: BillRun) -> dict[uuid.UUID, Decimal]:
    """The charges of the last regular bill of each flat, to compare with."""
    latest = (
        select(Invoice.id)
        .ext(distinct_on(Invoice.unit_id))
        .where(
            Invoice.society_id == uow.society_id,
            Invoice.kind != "supplementary",
            Invoice.starts_on < run.starts_on,
        )
        .order_by(Invoice.unit_id, Invoice.starts_on.desc(), Invoice.serial.desc())
    )
    return {
        row.unit_id: row.amount
        for row in uow.session.execute(
            select(Invoice.unit_id, func.sum(InvoiceLine.amount).label("amount"))
            .join(
                InvoiceLine,
                and_(
                    InvoiceLine.society_id == Invoice.society_id,
                    InvoiceLine.invoice_id == Invoice.id,
                ),
            )
            .where(
                Invoice.society_id == uow.society_id,
                Invoice.id.in_(latest),
                InvoiceLine.kind == "charge",
            )
            .group_by(Invoice.unit_id)
        )
    }


# Handing in and deciding


def submit_run(uow: SocietyUnitOfWork, clock: Clock, run_id: uuid.UUID) -> BillRun:
    uow.authorise(PREPARE_RUN)
    run = _open(uow, run_id, "draft")
    items = [one for one in _items(uow, run) if str(one.unit_id) not in run.left_out]
    if any(one.problems for one in items):
        raise RunHasProblems
    if not items:
        raise NothingToBill
    _require_open_month(uow, run.bill_date)
    run.status = "submitted"
    run.submitted_at, run.submitted_by = clock.now(), uow.context.actor.user_id
    run.decided_at = run.decided_by = run.decision_reason = None
    uow.session.flush()
    _audit(uow, clock, "submitted", run)
    return run


def withdraw_run(uow: SocietyUnitOfWork, clock: Clock, run_id: uuid.UUID) -> BillRun:
    """Takes it back for changes, or drops a draft."""
    uow.authorise(PREPARE_RUN)
    run = _open(uow, run_id, "draft", "submitted")
    run.status = "withdrawn" if run.status == "draft" else "draft"
    uow.session.flush()
    _audit(uow, clock, "withdrawn", run)
    return run


def reject_run(uow: SocietyUnitOfWork, clock: Clock, run_id: uuid.UUID, reason: str) -> BillRun:
    uow.authorise(APPROVE_RUN)
    run = _open(uow, run_id, "submitted")
    _require_second_person(uow, run)
    run.status = "draft"
    run.decided_at, run.decided_by = clock.now(), uow.context.actor.user_id
    run.decision_reason = reason
    uow.session.flush()
    _audit(uow, clock, "rejected", run, reason)
    return run


def approve_run(uow: SocietyUnitOfWork, clock: Clock, run_id: uuid.UUID) -> BillRun:
    """From here on the bills are issued in the background."""
    uow.authorise(APPROVE_RUN)
    require_recent_second_factor(uow, clock)
    run = _open(uow, run_id, "submitted")
    _require_second_person(uow, run)
    _require_open_month(uow, run.bill_date)
    run.status = "issuing"
    run.decided_at, run.decided_by = clock.now(), uow.context.actor.user_id
    uow.session.flush()
    _audit(uow, clock, "approved", run)
    publish(uow, BILL_BATCH_DUE, BillBatchDue(run_id=run.id), clock)
    return run


def continue_run(uow: SocietyUnitOfWork, clock: Clock, run_id: uuid.UUID) -> BillRun:
    """After something stopped it."""
    uow.authorise(APPROVE_RUN)
    run = _open(uow, run_id, "issuing")
    if run.problem is None:
        raise RunNotOpen
    run.problem = None
    uow.session.flush()
    _audit(uow, clock, "continued", run)
    publish(uow, BILL_BATCH_DUE, BillBatchDue(run_id=run.id), clock)
    return run


def _require_second_person(uow: SocietyUnitOfWork, run: BillRun) -> None:
    if uow.context.actor.user_id in (run.submitted_by, run.created_by, run.updated_by):
        raise SecondPersonNeeded


def _require_open_month(uow: SocietyUnitOfWork, day: date) -> None:
    period = find_period(uow, day, adjustment=False)
    if period is None or period.status != PeriodStatus.OPEN:
        raise PeriodNotOpen


# Issuing


class BillIssuer:
    """Consumer of `billing.bill_batch_due`. The person who approved is the one who posts."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock

    def handle(self, uow: SocietyUnitOfWork, received: Received[BillBatchDue]) -> None:
        run = get_row(uow, BillRun, received.payload.run_id, lock=True)
        if run.status != "issuing" or run.problem is not None:
            return
        try:
            with uow.session.begin_nested():
                uow.authorise(APPROVE_RUN)
                more = _issue_batch(uow, self._clock, run)
        except DomainError as error:
            log.warning("bill_run_stopped", run_id=run.id, code=error.code)
            self._stop(uow, run.id, error.code)
            return
        if more:
            publish(uow, BILL_BATCH_DUE, received.payload, self._clock)
        else:
            run.status, run.finished_at = "issued", self._clock.now()
            uow.session.flush()
            _audit(uow, self._clock, "issued", run)

    def give_up(self, uow: SocietyUnitOfWork, received: Received[BillBatchDue]) -> None:
        self._stop(uow, received.payload.run_id, "service.unavailable")

    def _stop(self, uow: SocietyUnitOfWork, run_id: uuid.UUID, code: str) -> None:
        run = get_row(uow, BillRun, run_id, lock=True)
        run.problem = code
        uow.session.flush()
        _audit(uow, self._clock, "stopped", run, code)


def _issue_batch(uow: SocietyUnitOfWork, clock: Clock, run: BillRun) -> bool:
    """Whether there is more to do. A bill that exists is never issued again."""
    waiting = uow.session.scalars(
        select(BillRunItem)
        .where(
            BillRunItem.society_id == uow.society_id,
            BillRunItem.run_id == run.id,
            BillRunItem.attempt == run.attempt,
            BillRunItem.unit_id.not_in([uuid.UUID(one) for one in run.left_out]),
            BillRunItem.position >= run.issued_up_to,
        )
        .order_by(BillRunItem.position)
        .limit(BATCH + 1)
    ).all()
    batch = waiting[:BATCH]
    if not batch:
        return False
    books = Books(uow)
    policy = get_row(uow, Policy, run.policy_id)
    accounts = lock_accounts(uow, {one.account_id for one in batch if one.account_id})
    units = known_units(uow, {one.unit_id for one in batch})
    people = known_parties(uow, {one.party_id for one in accounts.values()})
    heads = {
        str(head.id): head
        for head in uow.session.scalars(
            select(ChargeHead).where(ChargeHead.society_id == uow.society_id)
        )
    }
    cancelled = _cancelled(uow, run, units.keys()) if run.kind == "regular" else {}
    issued = []
    for item in batch:
        if item.account_id is None:
            raise RunHasProblems
        account = accounts[item.account_id]
        replaces = cancelled.get(item.unit_id)
        invoice = issue_bill(
            uow,
            clock,
            books,
            policy,
            NewBill(
                kind="replacement" if replaces else run.kind,
                run_id=run.id,
                replaces_id=replaces,
                account=account,
                unit_id=item.unit_id,
                flat=units[item.unit_id].label,
                billed_to=people[account.party_id].display_name,
                starts_on=run.starts_on,
                months=run.months,
                bill_date=run.bill_date,
                due_on=run.due_on,
                charges=[_part(books, heads[line["head_id"]], line) for line in item.lines],
                prepared_by=run.submitted_by,
            ),
        )
        if invoice:
            issued.append(invoice)
    _tell_owners(uow, clock, issued)
    run.issued_up_to = batch[-1].position + 1
    uow.session.flush()
    return len(waiting) > BATCH


def _tell_owners(uow: SocietyUnitOfWork, clock: Clock, bills: Sequence[Invoice]) -> None:
    logins = logins_of_accounts(uow, {bill.account_id for bill in bills})
    for bill in bills:
        payable = bill.total + bill.brought_forward
        values = {
            "name": NAMES["supplementary" if bill.kind == "supplementary" else "regular"],
            "span": span_name(bill.starts_on, bill.ends_on),
            "flat": bill.flat,
            "what": f"{rupees(payable)} to be paid by {day_name(bill.due_on)}."
            if payable > 0
            else "It is paid from your advance.",
        }
        new = NewMessage("billing.bill_issued", values, INVOICE, bill.id, one_of_many=True)
        tell_members(uow, clock, new, logins[bill.account_id])


def _part(books: Books, head: ChargeHead, line: Mapping[str, Any]) -> Part:
    return Part(
        "charge",
        line["name"],
        head.fund_id,
        account_of(books, head),
        Decimal(line["amount"]),
        head_id=head.id,
        charge_policy_id=uuid.UUID(line["policy_id"]),
        bears_interest=head.bears_interest,
        counts_for_gst=head.counts_for_gst,
        inputs=line["inputs"],
    )


def _cancelled(
    uow: SocietyUnitOfWork, run: BillRun, unit_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, uuid.UUID]:
    """The last cancelled bill of each flat for these months that nothing has replaced yet."""
    period = Range(run.starts_on, add_months(run.starts_on, run.months))
    replaced = select(Invoice.replaces_id).where(
        Invoice.society_id == uow.society_id, Invoice.replaces_id.is_not(None)
    )
    return {
        row.unit_id: row.invoice_id
        for row in uow.session.execute(
            select(BilledPeriod.unit_id, BilledPeriod.invoice_id)
            .where(
                BilledPeriod.society_id == uow.society_id,
                BilledPeriod.unit_id.in_(unit_ids),
                BilledPeriod.released_at.is_not(None),
                BilledPeriod.period.overlaps(period),
                BilledPeriod.invoice_id.not_in(replaced),
            )
            .order_by(BilledPeriod.released_at)
        )
    }


# Reading


@dataclass(frozen=True)
class RunTotals:
    bills: int
    problems: int
    charges: Decimal
    interest: Decimal
    tax: Decimal
    issued: int
    issued_total: Decimal

    @property
    def total(self) -> Decimal:
        return self.charges + self.interest + self.tax


@dataclass(frozen=True)
class RunItemShown:
    item: BillRunItem
    flat: str
    party: str | None
    left_out: bool
    invoice_id: uuid.UUID | None


@dataclass(frozen=True)
class RunShown:
    run: BillRun
    totals: RunTotals
    items: Sequence[RunItemShown]


def list_runs(uow: SocietyUnitOfWork) -> list[RunShown]:
    """The latest first, without the flats."""
    uow.authorise(READ_ACCOUNTS)
    rows = uow.session.scalars(
        select(BillRun)
        .where(BillRun.society_id == uow.society_id, BillRun.status != "withdrawn")
        .order_by(BillRun.id.desc())
        .limit(100)
    ).all()
    totals = _totals(uow, rows)
    return [RunShown(row, totals[row.id], ()) for row in rows]


def _totals(uow: SocietyUnitOfWork, runs: Sequence[BillRun]) -> dict[uuid.UUID, RunTotals]:
    ids = [run.id for run in runs]
    issued = {
        row.run_id: row
        for row in uow.session.execute(
            select(
                Invoice.run_id,
                func.count().label("bills"),
                func.sum(Invoice.total).label("total"),
            )
            .where(Invoice.society_id == uow.society_id, Invoice.run_id.in_(ids))
            .group_by(Invoice.run_id)
        )
    }
    left_out = func.jsonb_exists(BillRun.left_out, cast(BillRunItem.unit_id, Text))
    planned = {
        row.run_id: row
        for row in uow.session.execute(
            select(
                BillRunItem.run_id,
                func.count().label("bills"),
                func.count().filter(func.jsonb_array_length(BillRunItem.problems) > 0).label("bad"),
                func.sum(BillRunItem.charges).label("charges"),
                func.sum(BillRunItem.interest).label("interest"),
                func.sum(BillRunItem.tax).label("tax"),
            )
            .join(
                BillRun,
                and_(
                    BillRun.society_id == BillRunItem.society_id,
                    BillRun.id == BillRunItem.run_id,
                    BillRun.attempt == BillRunItem.attempt,
                ),
            )
            .where(BillRunItem.society_id == uow.society_id, BillRunItem.run_id.in_(ids), ~left_out)
            .group_by(BillRunItem.run_id)
        )
    }
    found = {}
    for run_id in ids:
        plan, done = planned.get(run_id), issued.get(run_id)
        found[run_id] = RunTotals(
            plan.bills if plan else 0,
            plan.bad if plan else 0,
            plan.charges if plan else ZERO,
            plan.interest if plan else ZERO,
            plan.tax if plan else ZERO,
            done.bills if done else 0,
            done.total if done else ZERO,
        )
    return found


def read_run(uow: SocietyUnitOfWork, run_id: uuid.UUID) -> RunShown:
    uow.authorise(READ_ACCOUNTS)
    run = get_row(uow, BillRun, run_id)
    items = _items(uow, run)
    units = known_units(uow, {one.unit_id for one in items})
    parties = {
        row.id: row.party_id
        for row in uow.session.scalars(
            select(ReceivableAccount).where(
                ReceivableAccount.society_id == uow.society_id,
                ReceivableAccount.id.in_({one.account_id for one in items if one.account_id}),
            )
        )
    }
    people = known_parties(uow, set(parties.values()))
    invoices = {
        row.unit_id: row.id
        for row in uow.session.execute(
            select(Invoice.unit_id, Invoice.id).where(
                Invoice.society_id == uow.society_id, Invoice.run_id == run_id
            )
        )
    }
    return RunShown(
        run,
        _totals(uow, [run])[run.id],
        [
            RunItemShown(
                one,
                units[one.unit_id].label,
                people[parties[one.account_id]].display_name if one.account_id else None,
                str(one.unit_id) in run.left_out,
                invoices.get(one.unit_id),
            )
            for one in items
        ],
    )


def _items(uow: SocietyUnitOfWork, run: BillRun) -> Sequence[BillRunItem]:
    return uow.session.scalars(
        select(BillRunItem)
        .where(
            BillRunItem.society_id == uow.society_id,
            BillRunItem.run_id == run.id,
            BillRunItem.attempt == run.attempt,
        )
        .order_by(BillRunItem.position)
    ).all()


def _open(uow: SocietyUnitOfWork, run_id: uuid.UUID, *statuses: str) -> BillRun:
    run = get_row(uow, BillRun, run_id, lock=True)
    if run.status not in statuses:
        raise RunNotOpen
    return run


def _audit(
    uow: SocietyUnitOfWork, clock: Clock, what: str, run: BillRun, reason: str | None = None
) -> None:
    values = {"kind": run.kind, "starts_on": run.starts_on, "bill_date": run.bill_date}
    audit(uow, clock, f"run.{what}", "bill_run", run.id, values, reason)
