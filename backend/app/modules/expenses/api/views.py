"""Turns what the use cases found into what the API shows."""

import uuid
from collections.abc import Collection, Sequence
from typing import Any

from app.core.database import SocietyUnitOfWork
from app.modules.access.public import names_of
from app.modules.accounting.public import AccountType, Books, Treatment
from app.modules.documents.public import known_files
from app.modules.expenses.api.schemas import (
    BankState,
    BankView,
    BillLineView,
    BillPreview,
    BillProblem,
    BillSummary,
    BillView,
    BillWarning,
    BudgetDraft,
    BudgetRowView,
    BudgetView,
    Choice,
    ChoicesView,
    FiguresView,
    FundChoice,
    ProposedPolicy,
    RuleChoice,
    SettlesView,
    SpendingPolicyView,
    VendorPaymentSummary,
    VendorPaymentView,
    VendorView,
)
from app.modules.expenses.application import bills, budgets, items, payments, policy, vendors
from app.modules.expenses.domain.withholding import Rule
from app.modules.expenses.infrastructure.tables import (
    Budget,
    PaymentVoucher,
    Vendor,
    VendorBank,
    VendorInvoice,
)
from app.modules.identity.public import ContactVault
from app.modules.society.public import present_nodes


def _pick(row: Any, view: Any, *without: str) -> dict[str, Any]:
    return {name: getattr(row, name) for name in view.model_fields.keys() - set(without)}


class People:
    """The names of whoever acted."""

    def __init__(self, uow: SocietyUnitOfWork, ids: Collection[uuid.UUID | None]) -> None:
        self._names = names_of(uow, set(ids))
        self._me = uow.context.actor.user_id

    def name(self, who: uuid.UUID | None) -> str | None:
        return self._names.get(who) if who else None

    def is_me(self, who: uuid.UUID | None) -> bool:
        return who is not None and who == self._me


def choices(uow: SocietyUnitOfWork, rules: Collection[Rule]) -> ChoicesView:
    books = Books(uow)

    def of(rows: Collection[Any]) -> list[Choice]:
        return [Choice(id=row.id, code=row.code, name=row.name) for row in rows]

    usable = [row for row in books.accounts.values() if row.active and not row.heading]
    plain = [row for row in usable if not (row.control or row.money or row.system_key)]
    return ChoicesView(
        expenses=of([row for row in plain if row.type == AccountType.EXPENSE]),
        assets=of([row for row in plain if row.type == AccountType.ASSET]),
        funds=[
            FundChoice(
                id=row.id,
                name=row.name,
                general=row.general,
                restricted=row.restricted,
                direct=row.treatment == Treatment.DIRECT,
            )
            for row in books.funds.values()
            if row.active
        ],
        cash=of([row for row in usable if row.money == "cash"]),
        banks=of([row for row in usable if row.money == "bank"]),
        buildings=[Choice(id=node.id, name=node.name) for node in present_nodes(uow)],
        tds_rules=[
            RuleChoice(
                key=rule.key,
                name=rule.name,
                section=rule.section,
                rate_individual=rule.individual,
                rate_others=rule.others,
                one_bill=rule.one_bill,
                year=rule.year,
            )
            for rule in rules
        ],
    )


def policy_view(uow: SocietyUnitOfWork, found: policy.PolicyShown) -> SpendingPolicyView:
    proposed = found.proposed
    people = People(uow, [proposed.created_by if proposed else None])
    return SpendingPolicyView(
        **_pick(found.rules, SpendingPolicyView, "decision", "proposed"),
        decision=found.current.decision if found.current else None,
        proposed=ProposedPolicy(
            **_pick(proposed, ProposedPolicy, "proposed_by", "proposed_by_me"),
            proposed_by=people.name(proposed.created_by),
            proposed_by_me=people.is_me(proposed.created_by),
        )
        if proposed
        else None,
    )


def vendor_view(vault: ContactVault, one: vendors.VendorShown) -> VendorView:
    row = one.vendor
    shown = ("name", "owed", "held_back", "advance")
    return VendorView(
        **_pick(row, VendorView, "pan_end", *shown),
        **{name: getattr(one, name) for name in shown},
        pan_end=vault.reveal(row.pan_encrypted)[-4:] if row.pan_encrypted else None,
    )


def bank_state(uow: SocietyUnitOfWork, vault: ContactVault, vendor_id: uuid.UUID) -> BankState:
    found = vendors.read_bank(uow, vendor_id)
    rows = (found.approved, found.proposed)
    people = People(uow, [row.created_by for row in rows if row])

    def view(row: VendorBank | None) -> BankView | None:
        if row is None:
            return None
        account = vault.reveal(row.account_encrypted)
        return BankView(
            **_pick(row, BankView, "account", "proposed_by", "proposed_by_me"),
            account=account if found.whole else f"••••{account[-4:]}",
            proposed_by=people.name(row.created_by),
            proposed_by_me=people.is_me(row.created_by),
        )

    return BankState(approved=view(found.approved), proposed=view(found.proposed))


def _decided(people: People, row: VendorInvoice | PaymentVoucher, end: str) -> dict[str, Any]:
    prepared = row.submitted_by or row.created_by
    return {
        "prepared_by": people.name(prepared),
        "prepared_by_me": people.is_me(prepared) or people.is_me(row.created_by),
        "approved_by": people.name(row.approved_by),
        "approved_by_me": people.is_me(row.approved_by),
        "seconded_by": people.name(row.seconded_by),
        "second_reasons": row.second_reasons,
        "alone": row.alone,
        "decision_reason": row.decision_reason,
        "cancel_asked": row.cancel_asked_at is not None and row.status != end,
        "cancel_asked_by": people.name(row.cancel_asked_by),
        "cancel_asked_by_me": people.is_me(row.cancel_asked_by),
        "cancel_reason": row.cancel_reason,
        "cancel_on": row.cancel_on,
    }


def _people_of(uow: SocietyUnitOfWork, row: VendorInvoice | PaymentVoucher) -> People:
    return People(
        uow,
        [row.submitted_by, row.created_by, row.approved_by, row.seconded_by, row.cancel_asked_by],
    )


def vendor_names(uow: SocietyUnitOfWork, ids: Collection[uuid.UUID]) -> dict[uuid.UUID, str]:
    rows: dict[uuid.UUID, Vendor] = items.all_vendors(uow)
    return items.names_of_vendors(uow, [row for key, row in rows.items() if key in ids])


def bill_summaries(uow: SocietyUnitOfWork, found: Sequence[bills.BillShown]) -> list[BillSummary]:
    names = vendor_names(uow, {one.bill.vendor_id for one in found})
    return [
        BillSummary(
            **_pick(one.bill, BillSummary, "vendor", "unpaid", "cancel_asked"),
            vendor=names[one.bill.vendor_id],
            unpaid=one.unpaid,
            cancel_asked=one.bill.cancel_asked_at is not None and one.bill.status == "posted",
        )
        for one in found
    ]


def preview(found: bills.Examined) -> BillPreview:
    return BillPreview(
        figures=FiguresView.model_validate(found.figures) if found.figures else None,
        second_reasons=list(found.second_reasons),
        warnings=[BillWarning.model_validate(one) for one in found.warnings],
        problems=[BillProblem(field=one.field, code=one.code) for one in found.problems],
    )


def bill_view(uow: SocietyUnitOfWork, found: bills.BillDetail) -> BillView:
    row, books = found.shown.bill, Books(uow)
    people = _people_of(uow, row)
    lines = [
        BillLineView(
            **_pick(one, BillLineView, "account", "fund"),
            account=books.accounts[one.account_id].name if one.account_id in books.accounts else "",
            fund=books.funds[one.fund_id].name if one.fund_id in books.funds else "",
        )
        for one in found.lines
    ]
    decided = _decided(people, row, "cancelled")
    return BillView(
        **_pick(row, BillView, "vendor", "unpaid", "lines", "now", "file_name", *decided),
        **decided,
        vendor=vendor_names(uow, {row.vendor_id})[row.vendor_id],
        unpaid=found.shown.unpaid,
        lines=lines,
        file_name=known_files(uow, [row.file_id])[row.file_id].file_name if row.file_id else None,
        now=preview(found.examined) if found.examined else None,
    )


def payment_summaries(
    uow: SocietyUnitOfWork, rows: Sequence[PaymentVoucher]
) -> list[VendorPaymentSummary]:
    names = vendor_names(uow, {row.vendor_id for row in rows if row.vendor_id})
    return [
        VendorPaymentSummary(
            **_pick(row, VendorPaymentSummary, "vendor", "cancel_asked"),
            vendor=names[row.vendor_id] if row.vendor_id else None,
            cancel_asked=row.cancel_asked_at is not None and row.status == "paid",
        )
        for row in rows
    ]


def payment_view(uow: SocietyUnitOfWork, payment_id: uuid.UUID) -> VendorPaymentView:
    row, settles = payments.read_payment(uow, payment_id)
    books, decided = Books(uow), _decided(_people_of(uow, row), row, "cancelled")
    summary = payment_summaries(uow, [row])[0].model_dump()
    return VendorPaymentView(
        **{**summary, **decided},
        money_account=books.accounts[row.money_account_id].name,
        fund=books.funds[row.fund_id].name if row.fund_id else None,
        tds_rule=row.tds_rule,
        entered_on=row.entered_on,
        entry_id=row.entry_id,
        settles=[
            SettlesView(
                label=one.label,
                side=one.side,
                fund=books.funds[one.fund_id].name if one.fund_id else None,
                amount=one.amount,
                document_id=one.document_id,
            )
            for one in settles
        ],
    )


def budget_view(uow: SocietyUnitOfWork, found: budgets.BudgetShown) -> BudgetView:
    return BudgetView(
        year_id=found.year_id,
        decision=found.approved.decision if found.approved else None,
        rows=[
            BudgetRowView(
                **_pick(one, BudgetRowView, "planned", "actual", "waiting", "left"),
                planned=one.spent.planned,
                actual=one.spent.actual,
                waiting=one.spent.waiting,
                left=one.spent.left,
            )
            for one in found.rows
        ],
        draft=budget_draft(uow, found.open) if found.open else None,
    )


def budget_draft(uow: SocietyUnitOfWork, row: Budget) -> BudgetDraft:
    who = row.submitted_by or row.created_by
    people = People(uow, [who])
    return BudgetDraft(
        **_pick(row, BudgetDraft, "prepared_by", "prepared_by_me"),
        prepared_by=people.name(who),
        prepared_by_me=people.is_me(who) or people.is_me(row.created_by),
    )
