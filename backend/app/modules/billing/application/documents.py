"""Bills, debit notes and credit notes: each with its number, its entry, and what it changes.

The callers have checked their permission, and hold the account.
"""

import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import Range

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.modules.accounting.public import (
    ZERO,
    Books,
    DocumentKind,
    EntryType,
    Line,
    Posting,
    SystemKey,
    add_months,
    number_document,
    post,
)
from app.modules.billing.application.credits import (
    CreditPlan,
    CreditSource,
    apply_advances,
    on_account,
    record_credit,
)
from app.modules.billing.application.interest_due import recount, store, too_much
from app.modules.billing.application.owed import Due, balances_of, dues_of
from app.modules.billing.domain.money import share_out, to_rupee
from app.modules.billing.domain.settling import Settled
from app.modules.billing.domain.tax import (
    RATE,
    RULE_VERSION,
    SERVICE_CODE,
    Assessed,
    GstMethod,
    MonthSoFar,
    assess,
    tax_on,
)
from app.modules.billing.infrastructure.tables import (
    BilledPeriod,
    Invoice,
    InvoiceLine,
    Note,
    NoteLine,
    OpenItem,
    OpenItemComponent,
    Policy,
    ReceivableAccount,
    TaxLine,
    TaxMonth,
)
from app.shared.identifiers import new_id

# Lines of a bill are kept in the society's records, so they are named in one language.
INTEREST_NAME = "Interest on overdue amounts"
TAX_NAME = "GST"
ROUNDING_NAME = "Rounding"
ONE_DAY = timedelta(days=1)
KIND_OF_COMPONENT = {"charge": "principal", "interest": "interest", "tax": "tax"}


@dataclass(frozen=True)
class Part:
    """A line of a new due. Rounding belongs to the component of another line."""

    kind: str
    name: str
    fund_id: uuid.UUID
    account_id: uuid.UUID
    amount: Decimal
    head_id: uuid.UUID | None = None
    charge_policy_id: uuid.UUID | None = None
    bears_interest: bool = False
    counts_for_gst: bool = False
    inputs: Mapping[str, str | None] = field(default_factory=dict)


@dataclass(frozen=True)
class NewItem:
    account_id: uuid.UUID
    source_type: str
    source_id: uuid.UUID
    reference: str
    due_on: date
    entered_on: date


def interest_part(books: Books, amount: Decimal) -> Part:
    account = books.system[SystemKey.INTEREST_ON_ARREARS].id
    return Part("interest", INTEREST_NAME, books.general.id, account, amount)


def tax_part(books: Books, amount: Decimal) -> Part:
    account = books.system[SystemKey.GST_PAYABLE].id
    return Part("tax", TAX_NAME, books.general.id, account, amount)


def _total(parts: Sequence[Part]) -> Decimal:
    return sum((part.amount for part in parts), ZERO)


def _round(books: Books, parts: Sequence[Part]) -> list[Part]:
    """To the whole rupee, as a part of the largest charge of the General fund."""
    change = to_rupee(_total(parts)) - _total(parts)
    general = [part for part in parts if part.kind == "charge" and part.fund_id == books.general.id]
    if not change or not general:
        return list(parts)
    largest = max(general, key=lambda part: part.amount)
    if largest.amount + change <= 0:
        return list(parts)
    account = books.system[SystemKey.ROUNDING].id
    rounding = Part(
        "rounding", ROUNDING_NAME, largest.fund_id, account, change, head_id=largest.head_id
    )
    return [*parts, rounding]


def _entry_lines(books: Books, account_id: uuid.UUID, parts: Sequence[Part]) -> list[Line]:
    """Of a bill or a debit note."""
    owed: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    earned: dict[tuple[uuid.UUID, uuid.UUID], Decimal] = defaultdict(lambda: ZERO)
    for part in parts:
        owed[part.fund_id] += part.amount
        earned[part.account_id, part.fund_id] += part.amount
    receivables = books.system[SystemKey.MEMBER_RECEIVABLES].id
    return [
        *(
            Line(receivables, fund_id, debit=amount, sub_ledger=on_account(account_id))
            for fund_id, amount in owed.items()
        ),
        *(
            Line(account, fund_id, credit=amount)
            if amount > 0
            else Line(account, fund_id, debit=-amount)
            for (account, fund_id), amount in earned.items()
        ),
    ]


def _add_item(
    uow: SocietyUnitOfWork, clock: Clock, new: NewItem, parts: Sequence[Part], entry_id: uuid.UUID
) -> list[uuid.UUID]:
    """The component of each part, in the same order."""
    components: list[OpenItemComponent] = []
    of_part: list[OpenItemComponent] = []
    for part in parts:
        if part.kind == "rounding":
            target = next(
                one for one in components if one.kind == "principal" and one.head_id == part.head_id
            )
            target.amount += part.amount
        else:
            target = OpenItemComponent(
                id=new_id(),
                society_id=uow.society_id,
                kind=KIND_OF_COMPONENT[part.kind],
                head_id=part.head_id,
                fund_id=part.fund_id,
                account_id=part.account_id,
                bears_interest=part.bears_interest,
                amount=part.amount,
            )
            components.append(target)
        of_part.append(target)
    item = OpenItem(
        id=new_id(),
        society_id=uow.society_id,
        account_id=new.account_id,
        source_type=new.source_type,
        source_id=new.source_id,
        reference=new.reference,
        due_on=new.due_on,
        original_due_on=new.due_on,
        interest_known=True,
        component_count=len(components),
        total=_total(parts),
        entry_id=entry_id,
        entered_on=new.entered_on,
        created_at=clock.now(),
    )
    uow.session.add(item)
    uow.session.flush()
    for component in components:
        component.item_id = item.id
    uow.session.add_all(components)
    uow.session.flush()
    return [one.id for one in of_part]


# GST


@dataclass(frozen=True)
class TaxDue:
    """What one document adds, by month."""

    months: Sequence[date]
    assessed: Assessed
    method: GstMethod
    counted: Decimal

    @property
    def amount(self) -> Decimal:
        return tax_on(self.assessed.taxable).total

    def with_late(self) -> TaxDue:
        """For a debit note, which can also tax what earlier bills should have taxed."""
        assessed = self.assessed
        taxed = [now + late for now, late in zip(assessed.taxed, assessed.late, strict=True)]
        return replace(self, assessed=Assessed(assessed.counted, taxed, [ZERO] * len(taxed)))


def tax_due(
    uow: SocietyUnitOfWork,
    policy: Policy,
    unit_id: uuid.UUID | None,
    first: date,
    months: int,
    counted: Decimal,
) -> TaxDue | None:
    """Nothing, if the society is not registered or nothing counts."""
    if policy.gst_method is None or unit_id is None or not counted:
        return None
    covered = [add_months(first, number) for number in range(months)]
    before = {
        row.month: MonthSoFar(row.counted, row.taxed)
        for row in uow.session.execute(
            select(
                TaxMonth.month,
                func.sum(TaxMonth.counted).label("counted"),
                func.sum(TaxMonth.taxed).label("taxed"),
            )
            .where(
                TaxMonth.society_id == uow.society_id,
                TaxMonth.unit_id == unit_id,
                TaxMonth.month.in_(covered),
            )
            .group_by(TaxMonth.month)
        )
    }
    method = GstMethod(policy.gst_method)
    assessed = assess(counted, [before.get(month, MonthSoFar()) for month in covered], method)
    return TaxDue(covered, assessed, method, counted)


def _record_tax(
    uow: SocietyUnitOfWork,
    document_type: str,
    document_id: uuid.UUID,
    unit_id: uuid.UUID,
    due: TaxDue,
) -> None:
    taxable = due.assessed.taxable
    _add_tax_line(
        uow, document_type, document_id, due.method, taxable or due.counted, bool(taxable)
    )
    uow.session.add_all(
        TaxMonth(
            id=new_id(),
            society_id=uow.society_id,
            unit_id=unit_id,
            month=month,
            document_id=document_id,
            counted=counted,
            taxed=taxed,
        )
        for month, counted, taxed in zip(
            due.months, due.assessed.counted, due.assessed.taxed, strict=True
        )
    )


def _add_tax_line(
    uow: SocietyUnitOfWork,
    document_type: str,
    document_id: uuid.UUID,
    method: str,
    amount: Decimal,
    taxed: bool,
) -> None:
    tax = tax_on(amount if taxed else ZERO)
    uow.session.add(
        TaxLine(
            id=new_id(),
            society_id=uow.society_id,
            document_type=document_type,
            document_id=document_id,
            service_code=SERVICE_CODE,
            treatment="taxed" if taxed else "exempt",
            method=method,
            rule_version=RULE_VERSION,
            taxable=amount,
            rate=RATE if taxed else ZERO,
            central=tax.central,
            state=tax.state,
            integrated=ZERO,
        )
    )


# Bills


@dataclass(frozen=True)
class NewBill:
    kind: str
    run_id: uuid.UUID
    replaces_id: uuid.UUID | None
    account: ReceivableAccount
    unit_id: uuid.UUID
    flat: str
    billed_to: str
    starts_on: date
    months: int
    bill_date: date
    due_on: date
    charges: Sequence[Part]
    prepared_by: uuid.UUID | None

    @property
    def counted(self) -> Decimal:
        return _total([part for part in self.charges if part.counts_for_gst])


def issue_bill(
    uow: SocietyUnitOfWork, clock: Clock, books: Books, policy: Policy, new: NewBill
) -> Invoice | None:
    """Interest and tax are worked out now, because something may have been paid since the bill
    was prepared. Nothing is issued if nothing is to be paid."""
    account = new.account
    regular = new.kind != "supplementary" and account.closed_to_bills_on is None
    correct_interest(uow, clock, account, new.bill_date)
    interest = recount(uow, account, new.bill_date) if regular else None
    tax = tax_due(uow, policy, new.unit_id, new.starts_on, new.months, new.counted)
    parts = list(new.charges)
    if interest and interest.net > 0:
        parts.append(interest_part(books, interest.net))
    if tax and tax.amount:
        parts.append(tax_part(books, tax.amount))
    if not parts:
        return None
    if policy.round_to_rupee:
        parts = _round(books, parts)
    invoice_id, total = new_id(), _total(parts)
    number = number_document(uow, DocumentKind.BILL, new.bill_date)
    before = balances_of(uow, [account.id])[account.id]
    entry = post(
        uow,
        clock,
        Posting(
            entry_type=EntryType.ORDINARY,
            entry_date=new.bill_date,
            narration=f"Bill {number.text}, {new.flat}",
            lines=_entry_lines(books, account.id, parts),
            source_type="billing.invoice",
            source_id=invoice_id,
            purpose="issue",
            prepared_by=new.prepared_by,
            reference=number.text,
        ),
    )
    invoice = Invoice(
        id=invoice_id,
        society_id=uow.society_id,
        year_id=number.year_id,
        serial=number.serial,
        number=number.text,
        kind=new.kind,
        replaces_id=new.replaces_id,
        run_id=new.run_id,
        account_id=account.id,
        unit_id=new.unit_id,
        flat=new.flat,
        billed_to=new.billed_to,
        starts_on=new.starts_on,
        ends_on=add_months(new.starts_on, new.months) - ONE_DAY,
        bill_date=new.bill_date,
        due_on=new.due_on,
        line_count=len(parts),
        total=total,
        brought_forward=before.net,
        payment_note=policy.payment_note,
        policy_id=policy.id,
        entry_id=entry.id,
        created_at=clock.now(),
    )
    uow.session.add(invoice)
    components = _add_item(
        uow,
        clock,
        NewItem(account.id, "invoice", invoice_id, number.text, new.due_on, new.bill_date),
        parts,
        entry.id,
    )
    uow.session.add_all(
        InvoiceLine(
            id=new_id(),
            society_id=uow.society_id,
            invoice_id=invoice_id,
            position=position,
            kind=part.kind,
            name=part.name,
            head_id=part.head_id,
            charge_policy_id=part.charge_policy_id,
            component_id=component_id,
            fund_id=part.fund_id,
            account_id=part.account_id,
            amount=part.amount,
            inputs=dict(part.inputs),
        )
        for position, (part, component_id) in enumerate(zip(parts, components, strict=True), 1)
    )
    if interest and interest.net > 0:
        charged_as = next(
            component_id
            for part, component_id in zip(parts, components, strict=True)
            if part.kind == "interest"
        )
        store(uow, clock, interest, charged_as)
    if new.kind != "supplementary":
        period = Range(new.starts_on, add_months(new.starts_on, new.months))
        uow.session.add_all(
            BilledPeriod(
                id=new_id(),
                society_id=uow.society_id,
                unit_id=new.unit_id,
                head_id=part.head_id,
                invoice_id=invoice_id,
                period=period,
            )
            for part in new.charges
        )
    if tax:
        _record_tax(uow, "invoice", invoice_id, new.unit_id, tax)
        _charge_late_tax(uow, clock, books, new, tax)
    uow.session.flush()
    apply_advances(uow, clock, account.id, new.bill_date)
    return invoice


def _charge_late_tax(
    uow: SocietyUnitOfWork, clock: Clock, books: Books, new: NewBill, due: TaxDue
) -> None:
    """This bill took a month over the limit, so earlier bills of that month are taxed after all."""
    late = due.assessed.taxable_late
    if not late:
        return
    note = add_debit_note(
        uow,
        clock,
        books,
        NewNote(
            account_id=new.account.id,
            cause="tax",
            reason="The bills of this month together are above the limit for GST",
            day=new.bill_date,
            parts=[tax_part(books, tax_on(late).total)],
            prepared_by=new.prepared_by,
        ),
        new.due_on,
    )
    nothing = [ZERO] * len(due.months)
    taxed_late = replace(due, assessed=Assessed(nothing, due.assessed.late, nothing))
    _record_tax(uow, "debit_note", note.id, new.unit_id, taxed_late)


# Notes


@dataclass(frozen=True)
class NewNote:
    account_id: uuid.UUID
    cause: str
    reason: str
    day: date
    parts: Sequence[Part]
    prepared_by: uuid.UUID | None


def add_debit_note(
    uow: SocietyUnitOfWork,
    clock: Clock,
    books: Books,
    new: NewNote,
    due_on: date,
    tax: tuple[uuid.UUID, TaxDue] | None = None,
) -> Note:
    """Something more that is owed. `tax` names the flat, if tax is part of it."""
    note = _new_note(uow, clock, "debit_note", new, None)
    note.entry_id = post(
        uow,
        clock,
        Posting(
            entry_type=EntryType.ORDINARY,
            entry_date=new.day,
            narration=f"Debit note {note.number}",
            lines=_entry_lines(books, new.account_id, new.parts),
            source_type="billing.note",
            source_id=note.id,
            purpose="issue",
            prepared_by=new.prepared_by,
            reference=note.number,
            reason=new.reason,
        ),
    ).id
    uow.session.add(note)
    components = _add_item(
        uow,
        clock,
        NewItem(new.account_id, "debit_note", note.id, note.number, due_on, new.day),
        new.parts,
        note.entry_id,
    )
    _add_note_lines(uow, note, new.parts, components)
    if tax:
        _record_tax(uow, "debit_note", note.id, *tax)
    apply_advances(uow, clock, new.account_id, new.day)
    return note


@dataclass(frozen=True)
class Reduction:
    """A part of an existing due that is taken off."""

    due: Due
    part: Part


@dataclass(frozen=True)
class TaxTaken:
    """What a credit note takes off the monthly totals of the bill it corrects."""

    document_id: uuid.UUID
    counted: Decimal
    taxed: Decimal


def add_credit_note(
    uow: SocietyUnitOfWork,
    clock: Clock,
    books: Books,
    new: NewNote,
    reductions: Sequence[Reduction],
    effective_on: date,
    tax: TaxTaken | None = None,
) -> Note:
    """Settles what is unpaid of these dues. What was paid already becomes an advance."""
    items = {one.due.item.id for one in reductions}
    note = _new_note(uow, clock, "credit_note", new, items.pop() if len(items) == 1 else None)
    taken: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    dues = {one.due.component.id: one.due for one in reductions}
    for one in reductions:
        taken[one.due.component.id] += one.part.amount
    settled = [
        Settled(component_id, dues[component_id].component.fund_id, amount)
        for component_id, taken_off in taken.items()
        if (amount := min(taken_off, dues[component_id].unpaid)) > 0
    ]
    plan = CreditPlan(new.account_id, note.total, settled)
    back = _entry_lines(books, new.account_id, new.parts)
    receivables = books.system[SystemKey.MEMBER_RECEIVABLES].id
    note.entry_id = post(
        uow,
        clock,
        Posting(
            entry_type=EntryType.ORDINARY,
            entry_date=new.day,
            narration=f"Credit note {note.number}",
            lines=[
                *(
                    replace(line, debit=line.credit, credit=line.debit)
                    for line in back
                    if line.account_id != receivables
                ),
                *plan.lines(books),
            ],
            source_type="billing.note",
            source_id=note.id,
            purpose="issue",
            prepared_by=new.prepared_by,
            reference=note.number,
            reason=new.reason,
        ),
    ).id
    uow.session.add(note)
    uow.session.flush()
    _add_note_lines(uow, note, new.parts, [one.due.component.id for one in reductions])
    source = CreditSource("credit_note", note.id, note.number, effective_on, new.day)
    record_credit(uow, clock, books, plan, source, note.entry_id)
    if tax:
        _take_tax_back(uow, note.id, tax)
    return note


def _new_note(
    uow: SocietyUnitOfWork, clock: Clock, kind: str, new: NewNote, item_id: uuid.UUID | None
) -> Note:
    number = number_document(uow, DocumentKind(kind), new.day)
    return Note(
        id=new_id(),
        society_id=uow.society_id,
        year_id=number.year_id,
        serial=number.serial,
        number=number.text,
        kind=kind,
        cause=new.cause,
        reason=new.reason,
        account_id=new.account_id,
        item_id=item_id,
        note_date=new.day,
        line_count=len(new.parts),
        total=_total(new.parts),
        created_at=clock.now(),
    )


def _add_note_lines(
    uow: SocietyUnitOfWork, note: Note, parts: Sequence[Part], components: Sequence[uuid.UUID]
) -> None:
    uow.session.flush()
    uow.session.add_all(
        NoteLine(
            id=new_id(),
            society_id=uow.society_id,
            note_id=note.id,
            position=position,
            kind=part.kind,
            name=part.name,
            component_id=component_id,
            fund_id=part.fund_id,
            account_id=part.account_id,
            amount=part.amount,
        )
        for position, (part, component_id) in enumerate(zip(parts, components, strict=True), 1)
    )
    uow.session.flush()


def _take_tax_back(uow: SocietyUnitOfWork, note_id: uuid.UUID, tax: TaxTaken) -> None:
    rows = uow.session.scalars(
        select(TaxMonth)
        .where(TaxMonth.society_id == uow.society_id, TaxMonth.document_id == tax.document_id)
        .order_by(TaxMonth.month)
    ).all()
    if not rows:
        return

    def split(amount: Decimal, by: Sequence[Decimal]) -> list[Decimal]:
        return share_out(amount, [Fraction(one) for one in by]) if any(by) else [ZERO] * len(by)

    counted = split(tax.counted, [row.counted for row in rows])
    taxed = split(tax.taxed, [row.taxed for row in rows])
    uow.session.add_all(
        TaxMonth(
            id=new_id(),
            society_id=uow.society_id,
            unit_id=row.unit_id,
            month=row.month,
            document_id=note_id,
            counted=-less,
            taxed=-less_taxed,
        )
        for row, less, less_taxed in zip(rows, counted, taxed, strict=True)
    )
    before = uow.session.scalars(
        select(TaxLine).where(
            TaxLine.society_id == uow.society_id, TaxLine.document_id == tax.document_id
        )
    ).one()
    _add_tax_line(
        uow, "credit_note", note_id, before.method, tax.taxed or tax.counted, bool(tax.taxed)
    )
    uow.session.flush()


def credited_so_far(uow: SocietyUnitOfWork, account_id: uuid.UUID) -> dict[uuid.UUID, Decimal]:
    """What credit notes have taken off each component. Never more than it was."""
    return {
        row.component_id: row.amount
        for row in uow.session.execute(
            select(NoteLine.component_id, func.sum(NoteLine.amount).label("amount"))
            .join(Note, (Note.society_id == NoteLine.society_id) & (Note.id == NoteLine.note_id))
            .where(
                Note.society_id == uow.society_id,
                Note.account_id == account_id,
                Note.kind == "credit_note",
            )
            .group_by(NoteLine.component_id)
        )
    }


def correct_interest(
    uow: SocietyUnitOfWork, clock: Clock, account: ReceivableAccount, day: date
) -> Note | None:
    """After something is known to have been settled earlier, or never owed: a credit note for
    interest that should not have been charged. If more is due, the next bill charges it."""
    found = recount(uow, account)
    if found.net > 0 or not found.wrong:
        return None
    store(uow, clock, found, None)
    left, reductions = -found.net, []
    books = Books(uow)
    dues = {due.component.id: due for due in dues_of(uow, [account.id])}
    credited = credited_so_far(uow, account.id)
    for component_id, amount in too_much(found).items():
        due = dues[component_id]
        # Some of it may have been waived.
        off = min(left, amount, due.component.amount - credited.get(component_id, ZERO))
        if off > 0:
            reductions.append(Reduction(due, interest_part(books, off)))
            left -= off
    if not reductions:
        return None
    return add_credit_note(
        uow,
        clock,
        books,
        NewNote(
            account_id=account.id,
            cause="late_information",
            reason="Interest was charged for days after the amount was settled",
            day=day,
            parts=[one.part for one in reductions],
            prepared_by=None,
        ),
        reductions,
        effective_on=day,
    )
