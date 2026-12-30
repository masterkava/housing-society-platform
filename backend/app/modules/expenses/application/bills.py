"""Bills and credit notes of vendors. One person enters them, another approves, and approval posts
what is owed."""

import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import func, or_, select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, NotFound
from app.core.fields import contains
from app.core.paging import id_from_cursor
from app.core.records import created, get_row, touch
from app.modules.accounting.public import (
    ZERO,
    AccountType,
    Books,
    DocumentKind,
    EntryType,
    Line,
    PeriodNotOpen,
    Posting,
    SystemKey,
    line_problems,
    number_document,
    post,
    swapped,
)
from app.modules.documents.public import StoredFile, known_files, use_file
from app.modules.expenses.application.budgets import over_budget, read_lines
from app.modules.expenses.application.common import (
    APPROVE,
    PREPARE,
    READ,
    SECOND,
    NotOpen,
    account_for,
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
    forget_decisions,
    hand_in,
    keep,
    may_refuse,
    require_asked,
)
from app.modules.expenses.domain.figures import (
    MOST_ROUNDING,
    BillLine,
    Figures,
    Withheld,
    billed,
    by_fund,
    take,
    work_out,
)
from app.modules.expenses.domain.vendors import number_key
from app.modules.expenses.domain.withholding import fiscal_year, rules_on
from app.modules.expenses.infrastructure.tables import Vendor, VendorInvoice, Withholding
from app.modules.identity.public import require_recent_second_factor
from app.shared.pagination import Page, encode_cursor

# Accounts that the program keeps, except the one for small differences.
_NOT_FOR_BILLS = frozenset(SystemKey) - {SystemKey.ROUNDING}


class BillEnteredBefore(Conflict):
    code = "expenses.bill_entered_before"
    title = "A bill of this vendor with this number was entered already"


class FiguresChanged(Conflict):
    code = "expenses.figures_changed"
    title = "Tax or advances have changed since this was handed in. Hand it in again"


class TaxPaidAlready(Conflict):
    code = "expenses.tax_paid_already"
    title = "The tax of this document was paid to the government, or somebody is about to"


@dataclass(frozen=True)
class LineInput:
    account_id: uuid.UUID | None
    fund_id: uuid.UUID
    amount: Decimal
    gst_rate: Decimal = ZERO
    claim_gst: bool = False
    description: str | None = None
    cost_centre_id: uuid.UUID | None = None


@dataclass(frozen=True)
class BillDetails:
    vendor_id: uuid.UUID
    their_number: str
    invoice_date: date
    narration: str
    lines: Sequence[LineInput]
    # As it is written on the bill.
    total: Decimal
    # Empty: after the days that this vendor usually gives.
    due_on: date | None = None
    reverse_charge: bool = False
    between_states: bool = False
    tds_rule: str | None = None
    tds_earlier: Decimal = ZERO
    retention: Decimal = ZERO
    retention_due_on: date | None = None
    resolution: str | None = None
    # Set for a credit note: the bill that it corrects.
    against_id: uuid.UUID | None = None
    # A picture or PDF of it, that this person uploaded.
    file_id: uuid.UUID | None = None


@dataclass(frozen=True)
class Warning:
    """Something to look at. It refuses nothing."""

    code: str
    amount: Decimal | None = None
    name: str | None = None


@dataclass(frozen=True)
class Examined:
    # None while the lines cannot be added up.
    figures: Figures | None
    second_reasons: Sequence[str]
    warnings: Sequence[Warning]
    problems: Sequence[FieldError]


# Checking


def preview_bill(
    uow: SocietyUnitOfWork, clock: Clock, new: BillDetails, bill_id: uuid.UUID | None = None
) -> Examined:
    uow.authorise(READ)
    books = Books(uow)
    vendor = get_row(uow, Vendor, new.vendor_id)
    return _examine(uow, clock, books, vendor, new, _lines(books, new), bill_id)


def _lines(books: Books, new: BillDetails) -> list[BillLine]:
    nothing = uuid.UUID(int=0)
    return [
        BillLine(
            account_for(books, one.account_id, one.fund_id) or nothing,
            one.fund_id,
            one.amount,
            one.gst_rate,
            one.claim_gst,
            one.description,
            one.cost_centre_id,
        )
        for one in new.lines
    ]


def _examine(
    uow: SocietyUnitOfWork,
    clock: Clock,
    books: Books,
    vendor: Vendor,
    new: BillDetails,
    lines: Sequence[BillLine],
    bill_id: uuid.UUID | None,
) -> Examined:
    problems = _line_problems(uow, books, lines) + _heading_problems(uow, clock, vendor, new)
    if not lines or any(one.amount <= 0 for one in lines):
        problems.append(FieldError("body.lines", "amount_needed", "Enter an amount on every line"))
        return Examined(None, (), (), problems)
    difference = new.total - billed(lines, reverse_charge=new.reverse_charge)
    if abs(difference) > MOST_ROUNDING:
        problems.append(
            FieldError("body.total", "does_not_add_up", "The lines do not add up to the bill")
        )
    if new.against_id is not None:
        problems += _credit_problems(uow, new)
        return Examined(
            work_out(lines, new.total, reverse_charge=new.reverse_charge), (), (), problems
        )
    advances = _advances(uow, vendor.id)
    figures = work_out(
        lines,
        new.total,
        reverse_charge=new.reverse_charge,
        withheld=_withheld(vendor, new),
        retention=new.retention,
        advances=[(one.unpaid, one.item.taxed) for one in advances],
    )
    if figures.payable < 0:
        problems.append(FieldError("body.retention", "too_much", "This is more than the bill"))
    warnings = _tax_warnings(uow, vendor, new, figures)
    if figures.advance_used:
        warnings.append(Warning("advance_used", figures.advance_used))
    over = [] if problems else over_budget(uow, books, new.invoice_date, lines, bill_id)
    warnings += [Warning("over_budget", amount, name) for name, amount in over]
    rules, reasons = current_rules(uow), []
    if rules.second_above is not None and new.total > rules.second_above:
        reasons.append("above_limit")
    if _uses_restricted(books, lines):
        if not new.resolution:
            problems.append(FieldError("body.resolution", "resolution_needed", "Name the decision"))
        if rules.restricted_second:
            reasons.append("restricted_fund")
    if over and rules.over_budget == "second":
        reasons.append("over_budget")
    return Examined(figures, reasons, warnings, problems)


def _uses_restricted(books: Books, lines: Sequence[BillLine]) -> bool:
    return any(
        fund.restricted for one in lines if (fund := books.funds.get(one.fund_id)) is not None
    )


def _line_problems(
    uow: SocietyUnitOfWork, books: Books, lines: Sequence[BillLine]
) -> list[FieldError]:
    problems = [
        one
        for one in line_problems(
            uow,
            books,
            [
                Line(one.account_id, one.fund_id, one.amount, cost_centre_id=one.cost_centre_id)
                for one in lines
            ],
        )
        if not one.field.endswith((".debit", ".sub_ledger_id"))
    ]
    for number, one in enumerate(lines):
        account = books.accounts.get(one.account_id)
        if account is None:
            continue
        ours = (
            one.account_id == books.funds[one.fund_id].balance_account_id
            if (one.fund_id in books.funds)
            else False
        )
        if (account.type not in (AccountType.EXPENSE, AccountType.ASSET) and not ours) or (
            account.control
            or account.money
            or account.system_key in _NOT_FOR_BILLS
            or (ours and books.funds[one.fund_id].treatment != "direct")
        ):
            problems.append(
                FieldError(f"body.lines.{number}.account_id", "not_for_bills", "Choose another")
            )
    return problems


def _heading_problems(
    uow: SocietyUnitOfWork, clock: Clock, vendor: Vendor, new: BillDetails
) -> list[FieldError]:
    problems = []

    def add(name: str, code: str, message: str) -> None:
        problems.append(FieldError(f"body.{name}", code, message))

    if not vendor.active:
        add("vendor_id", "not_active", "This vendor is no longer used")
    if new.invoice_date > today(clock):
        add("invoice_date", "in_future", "Not after today")
    if new.due_on is not None and new.due_on < new.invoice_date:
        add("due_on", "before_start", "Not before the date of the bill")
    if not number_key(new.their_number):
        add("their_number", "reference_needed", "Enter the number")
    if new.total <= 0:
        add("total", "amount_needed", "Enter an amount")
    if new.tds_rule and new.tds_rule not in rules_on(new.invoice_date):
        add("tds_rule", "unknown_rule", "There is no such rule for this date")
    if new.tds_earlier and not new.tds_rule:
        add("tds_earlier", "rule_needed", "Choose what tax is kept back for")
    if (new.retention > 0) != (new.retention_due_on is not None):
        add("retention_due_on", "date_needed", "Say how much is held back, and until when")
    elif new.retention_due_on is not None and new.retention_due_on < new.invoice_date:
        add("retention_due_on", "before_start", "Not before the date of the bill")
    if new.against_id is not None and (new.tds_rule or new.retention):
        add("tds_rule", "not_on_credit_notes", "A credit note keeps nothing back")
    try:
        entry_day(uow, clock, min(new.invoice_date, today(clock)), "body.invoice_date")
    except PeriodNotOpen:
        add("invoice_date", "period_not_open", "No month from this date on is open")
    return problems


def _credit_problems(uow: SocietyUnitOfWork, new: BillDetails) -> list[FieldError]:
    bill = uow.session.scalar(
        select(VendorInvoice).where(
            VendorInvoice.society_id == uow.society_id,
            VendorInvoice.id == new.against_id,
            VendorInvoice.vendor_id == new.vendor_id,
            VendorInvoice.kind == "invoice",
            VendorInvoice.status == "posted",
        )
    )
    if bill is None:
        return [FieldError("body.against_id", "unknown_bill", "Choose a bill of this vendor")]
    problems = []
    if bill.reverse_charge != new.reverse_charge:
        problems.append(FieldError("body.reverse_charge", "as_on_bill", "Same as on the bill"))
    before = uow.session.scalar(
        select(func.sum(VendorInvoice.total)).where(
            VendorInvoice.society_id == uow.society_id,
            VendorInvoice.against_id == bill.id,
            VendorInvoice.status == "posted",
        )
    )
    if new.total > bill.total - (before or ZERO):
        problems.append(FieldError("body.total", "more_than_bill", "This is more than the bill"))
    return problems


def _advances(uow: SocietyUnitOfWork, vendor_id: uuid.UUID) -> list[Left]:
    """Those with tax first: it was kept back already, so this bill needs less of it."""
    found = [one for one in items_left(uow, vendor_id=vendor_id) if one.item.side == "advance"]
    return sorted(found, key=lambda one: not one.item.taxed)


def _withheld(vendor: Vendor, new: BillDetails) -> Withheld | None:
    rule = rules_on(new.invoice_date).get(new.tds_rule or "")
    if rule is None:
        return None
    rate = rule.rate(individual=vendor.individual, has_pan=vendor.pan_encrypted is not None)
    return Withheld(rate, new.tds_earlier)


def _tax_warnings(
    uow: SocietyUnitOfWork, vendor: Vendor, new: BillDetails, figures: Figures
) -> list[Warning]:
    """What the limits of the law say. The accountant decides."""
    rule = rules_on(new.invoice_date).get(new.tds_rule or vendor.tds_rule or "")
    if rule is None:
        return []
    year = fiscal_year(new.invoice_date)
    rows = uow.session.scalars(
        select(VendorInvoice).where(
            VendorInvoice.society_id == uow.society_id,
            VendorInvoice.vendor_id == vendor.id,
            VendorInvoice.kind == "invoice",
            VendorInvoice.status == "posted",
            VendorInvoice.fiscal_year == year,
        )
    ).all()
    so_far = sum((row.taxable or ZERO for row in rows), ZERO)
    caught_up = sum((row.tds_earlier for row in rows), ZERO)
    untaxed = sum((row.taxable or ZERO for row in rows if not row.tds_rule), ZERO) - caught_up
    found = []
    expected = rule.expected(figures.taxable, so_far)
    if expected and not new.tds_rule:
        found.append(Warning("tds_expected", figures.taxable, rule.key))
    if new.tds_rule and not expected:
        found.append(Warning("tds_not_needed", name=rule.key))
    if expected and rule.year is not None and untaxed > new.tds_earlier:
        found.append(Warning("tds_earlier", untaxed, rule.key))
    if new.tds_rule and vendor.pan_encrypted is None:
        found.append(Warning("no_pan"))
    return found


# Entering


def save_bill(
    uow: SocietyUnitOfWork,
    clock: Clock,
    new: BillDetails,
    bill_id: uuid.UUID | None = None,
    based_on: int = 0,
) -> VendorInvoice:
    """A draft may still be wrong. Handing it in is refused until it is right."""
    uow.authorise(PREPARE)
    books = Books(uow)
    vendor = get_row(uow, Vendor, new.vendor_id, lock=True)
    if new.total <= 0:
        raise refuse("body.total", "amount_needed", "Enter an amount")
    values = {
        "their_number": new.their_number,
        "number_key": number_key(new.their_number),
        "invoice_date": new.invoice_date,
        "fiscal_year": fiscal_year(new.invoice_date),
        "due_on": new.due_on or new.invoice_date + timedelta(days=vendor.payment_days),
        "narration": new.narration,
        "lines": [_store(line) for line in _lines(books, new)],
        "total": new.total,
        "reverse_charge": new.reverse_charge,
        "between_states": new.between_states,
        "tds_rule": new.tds_rule,
        "tds_earlier": new.tds_earlier,
        "retention": new.retention,
        "retention_due_on": new.retention_due_on,
        "resolution": new.resolution,
    }
    kind = "credit_note" if new.against_id else "invoice"
    _refuse_repeated(uow, vendor.id, kind, values, bill_id)
    if bill_id is None:
        if new.against_id is not None:
            against = get_row(uow, VendorInvoice, new.against_id)
            if against.vendor_id != vendor.id:
                raise refuse("body.against_id", "unknown_bill", "Choose a bill of this vendor")
        row = VendorInvoice(
            **created(uow, clock),
            kind=kind,
            vendor_id=vendor.id,
            against_id=new.against_id,
            status="draft",
            second_reasons=[],
            alone=False,
            **values,
        )
        _attach(uow, row, new.file_id)
        uow.session.add(row)
        _save(uow, row)
        _audit(uow, clock, "entered", row)
        return row
    row = _locked(uow, bill_id, "draft")
    if (row.vendor_id, row.against_id) != (vendor.id, new.against_id):
        raise refuse("body.vendor_id", "stays", "Withdraw this and enter another")
    touch(uow, clock, row, based_on)
    for name, value in values.items():
        setattr(row, name, value)
    _attach(uow, row, new.file_id)
    _save(uow, row)
    _audit(uow, clock, "changed", row)
    return row


def _save(uow: SocietyUnitOfWork, row: VendorInvoice) -> None:
    """Amounts are read back with two decimals, as the database keeps them."""
    uow.session.flush()
    uow.session.refresh(row)


def _attach(uow: SocietyUnitOfWork, row: VendorInvoice, file_id: uuid.UUID | None) -> None:
    if file_id is not None and file_id != row.file_id:
        use_file(uow, file_id, "expenses.bill")
    row.file_id = file_id


def file_of(uow: SocietyUnitOfWork, bill_id: uuid.UUID) -> StoredFile:
    uow.authorise(READ)
    row = get_row(uow, VendorInvoice, bill_id)
    if row.file_id is None:
        raise NotFound
    return known_files(uow, [row.file_id])[row.file_id]


def _refuse_repeated(
    uow: SocietyUnitOfWork,
    vendor_id: uuid.UUID,
    kind: str,
    values: dict[str, Any],
    own: uuid.UUID | None,
) -> None:
    """The caller holds the vendor, so nobody enters the same bill at this moment."""
    before = uow.session.scalar(
        select(VendorInvoice.id).where(
            VendorInvoice.society_id == uow.society_id,
            VendorInvoice.vendor_id == vendor_id,
            VendorInvoice.kind == kind,
            VendorInvoice.number_key == values["number_key"],
            VendorInvoice.fiscal_year == values["fiscal_year"],
            VendorInvoice.status.not_in(("withdrawn", "cancelled")),
        )
    )
    if before is not None and before != own:
        raise BillEnteredBefore


def _store(line: BillLine) -> dict[str, Any]:
    return {
        "account_id": str(line.account_id),
        "fund_id": str(line.fund_id),
        "amount": f"{line.amount:.2f}",
        "gst_rate": f"{line.gst_rate:.2f}",
        "claim_gst": line.claim_gst,
        "description": line.description,
        "cost_centre_id": str(line.cost_centre_id) if line.cost_centre_id else None,
    }


def details_of(row: VendorInvoice) -> BillDetails:
    return BillDetails(
        row.vendor_id,
        row.their_number,
        row.invoice_date,
        row.narration,
        [
            LineInput(
                one.account_id if one.account_id.int else None,
                one.fund_id,
                one.amount,
                one.gst_rate,
                one.claim_gst,
                one.description,
                one.cost_centre_id,
            )
            for one in read_lines(row)
        ],
        row.total,
        row.due_on,
        row.reverse_charge,
        row.between_states,
        row.tds_rule,
        row.tds_earlier,
        row.retention,
        row.retention_due_on,
        row.resolution,
        row.against_id,
        row.file_id,
    )


def submit_bill(uow: SocietyUnitOfWork, clock: Clock, bill_id: uuid.UUID) -> VendorInvoice:
    uow.authorise(PREPARE)
    vendor, row = _hold(uow, bill_id, "draft")
    found = _again(uow, clock, Books(uow), vendor, row)
    if found.figures is None:
        raise NotOpen
    row.taxable, row.gst = found.figures.taxable, found.figures.gst
    row.tds, row.payable = found.figures.tds, found.figures.payable
    row.advance_used = found.figures.advance_used
    hand_in(uow, clock, row, found.second_reasons)
    uow.session.flush()
    _audit(uow, clock, "submitted", row)
    return row


def _again(
    uow: SocietyUnitOfWork, clock: Clock, books: Books, vendor: Vendor, row: VendorInvoice
) -> Examined:
    found = _examine(uow, clock, books, vendor, details_of(row), read_lines(row), row.id)
    refuse_if(found.problems)
    return found


def withdraw_bill(uow: SocietyUnitOfWork, clock: Clock, bill_id: uuid.UUID) -> VendorInvoice:
    """Takes a bill back for changes, or drops a draft."""
    uow.authorise(PREPARE)
    row = _locked(uow, bill_id, "draft", "submitted", "seconding")
    row.status = "withdrawn" if row.status == "draft" else "draft"
    forget_decisions(row)
    uow.session.flush()
    _audit(uow, clock, "withdrawn", row)
    return row


# Deciding


def approve_bill(uow: SocietyUnitOfWork, clock: Clock, bill_id: uuid.UUID) -> VendorInvoice:
    uow.authorise(APPROVE)
    require_recent_second_factor(uow, clock)
    vendor, row = _hold(uow, bill_id, "submitted")
    books, figures = _unchanged(uow, clock, vendor, row)
    if agree(uow, clock, row, row.total):
        _post(uow, clock, books, vendor, row, figures)
    uow.session.flush()
    _audit(uow, clock, "approved_alone" if row.alone else "approved", row)
    return row


def second_bill(uow: SocietyUnitOfWork, clock: Clock, bill_id: uuid.UUID) -> VendorInvoice:
    uow.authorise(SECOND)
    require_recent_second_factor(uow, clock)
    vendor, row = _hold(uow, bill_id, "seconding")
    books, figures = _unchanged(uow, clock, vendor, row)
    agree_second(uow, clock, row)
    _post(uow, clock, books, vendor, row, figures)
    uow.session.flush()
    _audit(uow, clock, "seconded", row)
    return row


def _unchanged(
    uow: SocietyUnitOfWork, clock: Clock, vendor: Vendor, row: VendorInvoice
) -> tuple[Books, Figures]:
    """Whoever approves has seen these figures, so others are not posted."""
    books = Books(uow)
    found = _again(uow, clock, books, vendor, row)
    now = found.figures
    if now is None or (now.tds, now.advance_used, now.payable) != (
        row.tds,
        row.advance_used,
        row.payable,
    ):
        raise FiguresChanged
    if set(found.second_reasons) - set(row.second_reasons):
        raise FiguresChanged
    return books, now


def reject_bill(
    uow: SocietyUnitOfWork, clock: Clock, bill_id: uuid.UUID, reason: str
) -> VendorInvoice:
    """Back to whoever entered it."""
    uow.authorise(READ)
    row = _locked(uow, bill_id, "submitted", "seconding")
    if row.status == "submitted":
        uow.authorise(APPROVE)
    may_refuse(uow, row, SECOND)
    row.status = "draft"
    forget_decisions(row)
    row.decision_reason = reason
    uow.session.flush()
    _audit(uow, clock, "rejected", row, reason)
    return row


# In the books


def _post(
    uow: SocietyUnitOfWork,
    clock: Clock,
    books: Books,
    vendor: Vendor,
    row: VendorInvoice,
    figures: Figures,
) -> None:
    lines = read_lines(row)
    day = entry_day(uow, clock, row.invoice_date, "body.invoice_date")
    credit_note = row.kind == "credit_note"
    entry_lines = _cost_lines(books, lines, figures, reverse_charge=row.reverse_charge)
    if credit_note:
        entry_lines = swapped(entry_lines)
    parts = by_fund(lines, figures, reverse_charge=row.reverse_charge)
    new_items: list[NewItem] = []
    settled: dict[uuid.UUID, Decimal] = {}
    if credit_note:
        used, rest = _use_credit(uow, row, {fund: part.total for fund, part in parts.items()})
        for left, amount in used:
            settled[left.item.id] = amount
            entry_lines.append(
                party_line(books, left.item.side, left.item.fund_id, vendor.party_id, debit=amount)
            )
        bill = get_row(uow, VendorInvoice, row.against_id) if row.against_id else None
        for fund, amount in rest.items():
            # Money that the vendor now holds. Tax was kept back from it if it was from the bill.
            taxed = bill is not None and bill.tds_rule is not None
            new_items.append(NewItem("advance", fund, amount, day, taxed=taxed))
            entry_lines.append(party_line(books, "advance", fund, vendor.party_id, debit=amount))
    else:
        tds = books.system[SystemKey.TDS_PAYABLE].id
        for fund, part in parts.items():
            entry_lines += [
                Line(tds, fund, credit=part.tds),
                party_line(books, "retention", fund, vendor.party_id, credit=part.retention),
                party_line(books, "payable", fund, vendor.party_id, credit=part.payable),
            ]
            new_items += [
                NewItem("payable", fund, part.payable, row.due_on),
                NewItem("retention", fund, part.retention, row.retention_due_on or row.due_on),
            ]
    advances = [] if credit_note else _advances(uow, vendor.id)
    from_advances = take(figures.advance_used, [one.unpaid for one in advances])
    on_payables = take(figures.advance_used, [part.payable for part in parts.values()])
    if figures.advance_used:
        for fund, amount in zip(parts, on_payables, strict=True):
            entry_lines.append(party_line(books, "payable", fund, vendor.party_id, debit=amount))
        for left, amount in zip(advances, from_advances, strict=True):
            settled[left.item.id] = amount
            entry_lines.append(
                party_line(books, "advance", left.item.fund_id, vendor.party_id, credit=amount)
            )
    number = number_document(
        uow, DocumentKind.VENDOR_CREDIT_NOTE if credit_note else DocumentKind.VENDOR_BILL, day
    )
    entry = post(
        uow,
        clock,
        Posting(
            entry_type=EntryType.ORDINARY,
            entry_date=day,
            narration=row.narration,
            lines=[one for one in entry_lines if one.debit or one.credit],
            source_type="expenses.vendor_invoice",
            source_id=row.id,
            purpose="post",
            prepared_by=preparer(uow, row),
            reference=row.their_number,
        ),
    )
    row.year_id, row.serial, row.number = number.year_id, number.serial, number.text
    row.entered_on, row.entry_id, row.status = day, entry.id, "posted"
    document = Document("invoice", row.id, day, entry.id)
    items = add_items(uow, clock, vendor.id, document, row.their_number, new_items)
    if figures.advance_used:
        payables = {one.fund_id: one.id for one in items if one.side == "payable"}
        for fund, amount in zip(parts, on_payables, strict=True):
            if amount:
                settled[payables[fund]] = amount
    settle(uow, clock, document, settled)
    if figures.tds:
        withhold(
            uow, clock, vendor, document, row.tds_rule or "", figures.tds_base, figures.tds,
            {fund: part.tds for fund, part in parts.items()}, row.invoice_date,
        )  # fmt: skip


def withhold(
    uow: SocietyUnitOfWork,
    clock: Clock,
    vendor: Vendor,
    document: Document,
    rule_key: str,
    base: Decimal,
    amount: Decimal,
    funds: dict[uuid.UUID, Decimal],
    rule_day: date,
) -> None:
    rule = rules_on(rule_day)[rule_key]
    uow.session.add(
        Withholding(
            **created(uow, clock),
            vendor_id=vendor.id,
            document_kind=document.kind,
            document_id=document.id,
            rule=rule.key,
            section=rule.section,
            base=base,
            rate=rule.rate(individual=vendor.individual, has_pan=vendor.pan_encrypted is not None),
            amount=amount,
            funds={str(fund): f"{part:.2f}" for fund, part in funds.items() if part},
            withheld_on=document.entered_on,
        )
    )
    uow.session.flush()


def _cost_lines(
    books: Books, lines: Sequence[BillLine], figures: Figures, *, reverse_charge: bool
) -> list[Line]:
    """What the society pays for, and the tax that it may claim or owes itself."""
    found = []
    for one in lines:
        found.append(
            Line(one.account_id, one.fund_id, debit=one.cost, cost_centre_id=one.cost_centre_id)
        )
        if one.claim_gst:
            found.append(Line(books.system[SystemKey.GST_INPUT].id, one.fund_id, debit=one.gst))
        if reverse_charge:
            own = books.system[SystemKey.GST_REVERSE_CHARGE].id
            found.append(Line(own, one.fund_id, credit=one.gst))
    if figures.rounding:
        found.append(
            Line(
                books.system[SystemKey.ROUNDING].id,
                books.general.id,
                debit=max(figures.rounding, ZERO),
                credit=max(-figures.rounding, ZERO),
            )
        )
    return found


def _use_credit(
    uow: SocietyUnitOfWork, note: VendorInvoice, funds: dict[uuid.UUID, Decimal]
) -> tuple[list[tuple[Left, Decimal]], dict[uuid.UUID, Decimal]]:
    """Lowers what is unpaid of the bill, first in the same fund. The rest becomes an advance."""
    open_items = [
        one
        for one in items_left(uow, document_ids=[note.against_id] if note.against_id else [])
        if one.item.side == "payable"
    ]
    unpaid = {one.item.id: one.unpaid for one in open_items}
    used: dict[uuid.UUID, Decimal] = {}
    rest = dict(funds)
    for same_fund in (True, False):
        for one in open_items:
            for fund in rest:
                if same_fund and fund != one.item.fund_id:
                    continue
                amount = min(rest[fund], unpaid[one.item.id])
                rest[fund] -= amount
                unpaid[one.item.id] -= amount
                used[one.item.id] = used.get(one.item.id, ZERO) + amount
    return (
        [(one, used[one.item.id]) for one in open_items if used.get(one.item.id)],
        {fund: amount for fund, amount in rest.items() if amount},
    )


# Taking back


def ask_to_cancel_bill(
    uow: SocietyUnitOfWork, clock: Clock, bill_id: uuid.UUID, on: date, reason: str
) -> VendorInvoice:
    uow.authorise(PREPARE)
    row = _locked(uow, bill_id, "posted")
    if row.cancel_asked_at is not None:
        raise NotOpen
    check_cancel_day(clock, row.entered_on, on)
    ask_to_cancel(uow, clock, row, reason)
    row.cancel_on = on
    uow.session.flush()
    _audit(uow, clock, "cancellation_asked", row, reason)
    return row


def check_cancel_day(clock: Clock, entered_on: date | None, on: date) -> None:
    if on > today(clock):
        raise refuse("body.on", "in_future", "Not after today")
    if entered_on is not None and on < entered_on:
        raise refuse("body.on", "before_entered", "Not before it was entered")


def cancel_bill(uow: SocietyUnitOfWork, clock: Clock, bill_id: uuid.UUID) -> VendorInvoice:
    """The number is not used again. Refused if something was paid on it."""
    uow.authorise(APPROVE)
    require_recent_second_factor(uow, clock)
    _, row = _hold(uow, bill_id, "posted")
    require_asked(uow, row)
    drop_withholding(uow, row.id, row.cancel_on)
    take_back(uow, clock, row, "invoice")
    row.status, row.cancelled_by = "cancelled", uow.context.actor.user_id
    uow.session.flush()
    _audit(uow, clock, "cancelled", row, row.cancel_reason)
    return row


def refuse_bill_cancellation(
    uow: SocietyUnitOfWork, clock: Clock, bill_id: uuid.UUID, reason: str
) -> VendorInvoice:
    uow.authorise(APPROVE)
    row = _locked(uow, bill_id, "posted")
    require_asked(uow, row)
    keep(row)
    uow.session.flush()
    _audit(uow, clock, "cancellation_refused", row, reason)
    return row


def drop_withholding(uow: SocietyUnitOfWork, document_id: uuid.UUID, on: date | None) -> None:
    tax = uow.session.scalar(
        select(Withholding)
        .where(Withholding.society_id == uow.society_id, Withholding.document_id == document_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if tax is None:
        return
    if tax.payment_id is not None:
        raise TaxPaidAlready
    tax.cancelled_on = on


# Shared


def _locked(uow: SocietyUnitOfWork, bill_id: uuid.UUID, *statuses: str) -> VendorInvoice:
    row = get_row(uow, VendorInvoice, bill_id, lock=True)
    if row.status not in statuses:
        raise NotOpen
    return row


def _hold(
    uow: SocietyUnitOfWork, bill_id: uuid.UUID, *statuses: str
) -> tuple[Vendor, VendorInvoice]:
    """The vendor first. Whoever holds them may change what is owed to them."""
    vendor_id = get_row(uow, VendorInvoice, bill_id).vendor_id
    return get_row(uow, Vendor, vendor_id, lock=True), _locked(uow, bill_id, *statuses)


def _audit(
    uow: SocietyUnitOfWork, clock: Clock, what: str, row: VendorInvoice, reason: str | None = None
) -> None:
    values: dict[str, str | Decimal | date | bool | None] = {
        "kind": row.kind,
        "their_number": row.their_number,
        "total": row.total,
        "status": row.status,
    }
    audit(uow, clock, f"invoice.{what}", "vendor_invoice", row.id, values, reason)


# Reading

type Show = Literal["all", "draft", "waiting", "posted", "unpaid", "to_cancel"]


@dataclass(frozen=True)
class BillShown:
    bill: VendorInvoice
    unpaid: Decimal


@dataclass(frozen=True)
class BillDetail:
    shown: BillShown
    lines: Sequence[BillLine]
    # What it would come to now. Of a posted bill only what is stored.
    examined: Examined | None


def list_bills(
    uow: SocietyUnitOfWork,
    *,
    show: Show = "all",
    vendor_id: uuid.UUID | None = None,
    search: str | None = None,
    cursor: str | None = None,
    limit: int = 50,
) -> Page[BillShown]:
    """The latest first."""
    uow.authorise(READ)
    query = select(VendorInvoice).where(
        VendorInvoice.society_id == uow.society_id, VendorInvoice.status != "withdrawn"
    )
    if show == "waiting":
        query = query.where(VendorInvoice.status.in_(("submitted", "seconding")))
    elif show == "unpaid":
        ids = {one.item.document_id for one in items_left(uow) if one.item.side == "payable"}
        query = query.where(VendorInvoice.id.in_(ids))
    elif show == "to_cancel":
        query = query.where(
            VendorInvoice.cancel_asked_at.is_not(None), VendorInvoice.status == "posted"
        )
    elif show != "all":
        query = query.where(VendorInvoice.status == show)
    if vendor_id is not None:
        query = query.where(VendorInvoice.vendor_id == vendor_id)
    if search:
        found = contains(search)
        query = query.where(
            or_(
                VendorInvoice.their_number.ilike(found),
                VendorInvoice.number.ilike(found),
                VendorInvoice.narration.ilike(found),
            )
        )
    if cursor:
        query = query.where(VendorInvoice.id < id_from_cursor(cursor))
    rows = uow.session.scalars(query.order_by(VendorInvoice.id.desc()).limit(limit + 1)).all()
    shown = rows[:limit]
    more = encode_cursor(shown[-1].id) if len(rows) > limit else None
    return Page(_with_unpaid(uow, shown), more)


def _with_unpaid(uow: SocietyUnitOfWork, rows: Collection[VendorInvoice]) -> list[BillShown]:
    unpaid: dict[uuid.UUID, Decimal] = {}
    for one in items_left(uow, document_ids={row.id for row in rows}):
        if one.item.side == "payable":
            of = one.item.document_id
            unpaid[of] = unpaid.get(of, ZERO) + one.unpaid
    return [BillShown(row, unpaid.get(row.id, ZERO)) for row in rows]


def read_bill(uow: SocietyUnitOfWork, clock: Clock, bill_id: uuid.UUID) -> BillDetail:
    uow.authorise(READ)
    row = get_row(uow, VendorInvoice, bill_id)
    examined = None
    if row.status in ("draft", "submitted", "seconding"):
        vendor = get_row(uow, Vendor, row.vendor_id)
        examined = _examine(
            uow, clock, Books(uow), vendor, details_of(row), read_lines(row), row.id
        )
    return BillDetail(_with_unpaid(uow, [row])[0], read_lines(row), examined)
