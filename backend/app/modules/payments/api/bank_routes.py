"""Statements of the bank, and what in the books they belong to."""

import uuid
from collections.abc import Sequence
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import Query

from app.core.database import SocietyUnitOfWork
from app.core.fields import Cursor, Day, Limit, Search
from app.core.http import ClockDep, in_society, society_router
from app.modules.access.public import names_of
from app.modules.payments.api.bank_schemas import (
    BankAccountChange,
    BankAccountInput,
    BankAccountList,
    BankAccountView,
    BankFiguresView,
    BankMatchView,
    BankMoveView,
    BankStartInput,
    BankStartView,
    BankStatementView,
    BookItemList,
    BookItemView,
    FileLineView,
    FileProblemView,
    LineChequeInput,
    LineReceiptInput,
    LineVouchersInput,
    MatchedView,
    MatchesInput,
    PartView,
    ReconciliationInput,
    ReconciliationList,
    ReconciliationReason,
    ReconciliationSummary,
    ReconciliationView,
    StatementCheck,
    StatementImport,
    StatementImported,
    StatementInput,
    StatementLayout,
    StatementLineList,
    StatementLineView,
    StatementList,
    SuggestionView,
)
from app.modules.payments.api.routes import CONFLICT, payment_view, shares_of
from app.modules.payments.api.schemas import PaymentView
from app.modules.payments.application import (
    bank_accounts,
    from_lines,
    matching,
    reconciling,
    statements,
)
from app.modules.payments.application.bank_accounts import COMPLETE, IMPORT, PREPARE, READ_BANK
from app.modules.payments.application.recording import CONFIRM, RECORD
from app.modules.payments.domain.statement_files import Layout
from app.modules.payments.infrastructure.bank_tables import (
    BankStatement,
    Reconciliation,
    StatementLine,
)

router = society_router("payments")

Reads = Annotated[SocietyUnitOfWork, in_society(READ_BANK)]
Imports = Annotated[SocietyUnitOfWork, in_society(IMPORT)]
Prepares = Annotated[SocietyUnitOfWork, in_society(PREPARE)]
Completes = Annotated[SocietyUnitOfWork, in_society(COMPLETE)]
Records = Annotated[SocietyUnitOfWork, in_society(RECORD)]
Confirms = Annotated[SocietyUnitOfWork, in_society(CONFIRM)]
_SHOWN = 20


# Accounts


def _account(one: bank_accounts.AccountShown) -> BankAccountView:
    row = one.account
    same = BankAccountView.model_fields.keys() - {"id", "version", "bank_name", "number_end"}
    values: dict[str, Any] = {name: getattr(one, name) for name in same}
    return BankAccountView(
        **values,
        id=row.id if row else None,
        version=row.version if row else None,
        bank_name=row.bank_name if row else None,
        number_end=row.number_end if row else None,
    )


@router.get(
    "/bank-accounts",
    operation_id="listBankAccounts",
    summary="Every bank account of the books, and how far the bank has confirmed it",
)
def get_accounts(uow: Reads, clock: ClockDep) -> BankAccountList:
    return BankAccountList(
        items=[_account(one) for one in bank_accounts.list_bank_accounts(uow, clock)]
    )


@router.post(
    "/bank-accounts",
    operation_id="addBankAccount",
    summary="Say at which bank an account of the books is",
    status_code=201,
    responses=CONFLICT,
)
def post_account(uow: Imports, clock: ClockDep, body: BankAccountInput) -> BankAccountView:
    row = bank_accounts.add_bank_account(uow, clock, **body.model_dump())
    return _account(bank_accounts.show_bank_account(uow, clock, row))


@router.get("/bank-accounts/{account_id}", operation_id="getBankAccount", summary="One of them")
def get_account(uow: Reads, clock: ClockDep, account_id: uuid.UUID) -> BankAccountView:
    return _account(bank_accounts.read_bank_account(uow, clock, account_id))


@router.put(
    "/bank-accounts/{account_id}",
    operation_id="updateBankAccount",
    summary="Correct the name of the bank or the number",
    responses=CONFLICT,
)
def put_account(
    uow: Imports, clock: ClockDep, account_id: uuid.UUID, body: BankAccountChange
) -> BankAccountView:
    row = bank_accounts.change_bank_account(uow, clock, account_id, **body.model_dump())
    return _account(bank_accounts.show_bank_account(uow, clock, row))


# Statements


def _new_statement(body: StatementInput) -> statements.NewStatement:
    return statements.NewStatement(
        body.rows,
        Layout(**body.layout.model_dump()) if body.layout else None,
        body.opening,
        body.closing,
        body.from_on,
        body.until_on,
    )


def _statements(uow: SocietyUnitOfWork, rows: Sequence[BankStatement]) -> list[BankStatementView]:
    names = names_of(uow, {row.created_by for row in rows})
    same = BankStatementView.model_fields.keys() - {"added_by"}
    return [
        BankStatementView(
            **{name: getattr(row, name) for name in same},
            added_by=names.get(row.created_by) if row.created_by else None,
        )
        for row in rows
    ]


@router.post(
    "/bank-accounts/{account_id}/statement-check",
    operation_id="checkBankStatement",
    summary="Read a file and say what would be added. Nothing is kept",
)
def post_check(
    uow: Imports, clock: ClockDep, account_id: uuid.UUID, body: StatementInput
) -> StatementCheck:
    found = statements.examine_statement(uow, clock, account_id, _new_statement(body))
    read = found.read
    return StatementCheck(
        titles=list(read.titles),
        layout=StatementLayout(**asdict(read.layout)) if read.layout else None,
        from_on=found.from_on,
        until_on=found.until_on,
        opening=read.opening,
        closing=read.closing,
        line_count=len(read.lines),
        new_count=len(found.new),
        skipped=read.skipped,
        lines=[
            FileLineView(
                on=one.on,
                amount=one.amount,
                description=one.description,
                reference=one.reference,
                balance=one.balance,
                known=bool(found.new) and place not in found.new,
            )
            for place, one in enumerate(read.lines[:_SHOWN])
        ],
        problems=[
            FileProblemView(code=one.code, row=one.row, detail=one.detail)
            for one in found.problems[:_SHOWN]
        ],
    )


@router.post(
    "/bank-accounts/{account_id}/statements",
    operation_id="importBankStatement",
    summary="Add the lines of a file that are not here yet, and match what is certain",
    status_code=201,
    responses=CONFLICT,
)
def post_statement(
    uow: Imports, clock: ClockDep, account_id: uuid.UUID, body: StatementImport
) -> StatementImported:
    done = statements.import_statement(uow, clock, account_id, _new_statement(body), body.file_name)
    return StatementImported(statement=_statements(uow, [done.statement])[0], matched=done.matched)


@router.get(
    "/bank-accounts/{account_id}/statements",
    operation_id="listBankStatements",
    summary="The files that were added, the latest first",
)
def get_statements(
    uow: Reads, account_id: uuid.UUID, cursor: Cursor = None, limit: Limit = 50
) -> StatementList:
    page = statements.list_statements(uow, account_id, cursor, limit)
    return StatementList(items=_statements(uow, page.items), next_cursor=page.next_cursor)


@router.post(
    "/bank-statements/{statement_id}/remove",
    operation_id="removeBankStatement",
    summary="Take back the last file, if it was the wrong one and nothing is matched to it",
    status_code=204,
    responses=CONFLICT,
)
def post_remove(
    uow: Imports, clock: ClockDep, statement_id: uuid.UUID, body: ReconciliationReason
) -> None:
    statements.remove_statement(uow, clock, statement_id, body.reason)


# Matching


def _move(row: StatementLine) -> dict[str, Any]:
    return {
        "id": row.id,
        "on": row.booked_on,
        "amount": row.amount,
        "description": row.description,
        "reference": row.reference,
    }


def _item(one: matching.ItemShown) -> BookItemView:
    return BookItemView(**asdict(one))


def _line(one: matching.LineShown) -> StatementLineView:
    match = one.match
    return StatementLineView(
        **_move(one.line),
        balance=one.line.balance,
        match=BankMatchView.model_validate(
            {
                "id": match.match.id,
                "how": match.match.how,
                "locked": match.match.reconciliation_id is not None,
                "lines": [BankMoveView(**_move(row)) for row in match.lines],
                "items": [_item(item) for item in match.items],
            }
        )
        if match
        else None,
        suggestions=[SuggestionView(**asdict(fit)) for fit in one.suggestions],
        voucher_id=one.voucher_id,
    )


@router.get(
    "/bank-accounts/{account_id}/statement-lines",
    operation_id="listStatementLines",
    summary="Lines of the statements. Open ones come with what they may be",
)
def get_lines(
    uow: Reads,
    account_id: uuid.UUID,
    show: Annotated[matching.ShowLines, Query()] = "open",
    search: Search = None,
    cursor: Cursor = None,
    limit: Limit = 50,
) -> StatementLineList:
    page = matching.list_lines(
        uow, account_id, show=show, search=search, cursor=cursor, limit=limit
    )
    return StatementLineList(items=[_line(one) for one in page.items], next_cursor=page.next_cursor)


@router.get(
    "/bank-accounts/{account_id}/book-items",
    operation_id="listOpenBookItems",
    summary="What the books have and the bank has not shown, the oldest first",
)
def get_items(
    uow: Reads, account_id: uuid.UUID, search: Search = None, limit: Limit = 100
) -> BookItemList:
    items, total = matching.list_items(uow, account_id, search=search, limit=limit)
    return BookItemList(items=[_item(one) for one in items], total=total)


@router.post(
    "/bank-accounts/{account_id}/match-again",
    operation_id="matchBankLines",
    summary="Match what is certain, after something was entered in the books",
)
def post_again(uow: Prepares, clock: ClockDep, account_id: uuid.UUID) -> MatchedView:
    return MatchedView(matched=matching.match_again(uow, clock, account_id))


@router.post(
    "/bank-accounts/{account_id}/matches",
    operation_id="createBankMatches",
    summary="Say which movements are the same money. Each match has equal amounts on both sides",
    status_code=201,
    responses=CONFLICT,
)
def post_matches(
    uow: Prepares, clock: ClockDep, account_id: uuid.UUID, body: MatchesInput
) -> MatchedView:
    wanted = [matching.Together(one.line_ids, one.item_ids) for one in body.matches]
    return MatchedView(matched=len(matching.match_by_hand(uow, clock, account_id, wanted)))


@router.post(
    "/bank-matches/{match_id}/undo",
    operation_id="undoBankMatch",
    summary="Take a match back. The books stay as they are",
    status_code=204,
    responses=CONFLICT,
)
def post_undo(uow: Prepares, clock: ClockDep, match_id: uuid.UUID) -> None:
    matching.undo_match(uow, clock, match_id)


@router.post(
    "/statement-lines/{line_id}/receipt",
    operation_id="recordPaymentFromLine",
    summary="Record money of a member that only the bank has, and give the receipts",
    status_code=201,
    responses=CONFLICT,
)
def post_line_receipt(
    uow: Records, clock: ClockDep, line_id: uuid.UUID, body: LineReceiptInput
) -> PaymentView:
    payment = from_lines.record_from_line(
        uow,
        clock,
        line_id,
        shares_of(body.shares),
        body.payer,
        body.note,
        not_the_same=body.not_the_same,
    )
    return payment_view(uow, payment)


@router.post(
    "/statement-lines/{line_id}/clear-cheque",
    operation_id="clearChequeFromLine",
    summary="This line is a cheque in hand. Not by the person who took it",
    responses=CONFLICT,
)
def post_line_cheque(
    uow: Confirms, clock: ClockDep, line_id: uuid.UUID, body: LineChequeInput
) -> PaymentView:
    return payment_view(uow, from_lines.clear_from_line(uow, clock, line_id, body.payment_id))


@router.post(
    "/bank-accounts/{account_id}/line-vouchers",
    operation_id="proposeLineVouchers",
    summary="Prepare a voucher for each of these charges or interest. Another person posts them",
    status_code=201,
    responses=CONFLICT,
)
def post_vouchers(
    uow: Prepares, clock: ClockDep, account_id: uuid.UUID, body: LineVouchersInput
) -> MatchedView:
    made = from_lines.propose_vouchers(
        uow, clock, account_id, body.line_ids, body.account_id, body.narration
    )
    return MatchedView(matched=made)


# The start


def _carried(body: BankStartInput) -> list[reconciling.Carried]:
    return [reconciling.Carried(**one.model_dump()) for one in body.carried]


@router.post(
    "/bank-accounts/{account_id}/start-check",
    operation_id="checkBankStart",
    summary="How the bank and the books stood when the statements began, and what is unexplained",
    responses=CONFLICT,
)
def post_start_check(uow: Reads, account_id: uuid.UUID, body: BankStartInput) -> BankStartView:
    found = reconciling.examine_start(uow, account_id, set(body.waiting), _carried(body))
    return BankStartView(
        on=found.on,
        bank_balance=found.bank_balance,
        book_balance=found.book_balance,
        on_the_way=found.on_the_way,
        difference=found.difference,
        items=[_item(one) for one in found.items],
    )


@router.post(
    "/bank-accounts/{account_id}/start",
    operation_id="setBankStart",
    summary="Keep what explains the difference at the start",
    status_code=204,
    responses=CONFLICT,
)
def post_start(uow: Prepares, clock: ClockDep, account_id: uuid.UUID, body: BankStartInput) -> None:
    reconciling.set_start(uow, clock, account_id, set(body.waiting), _carried(body))


@router.post(
    "/bank-accounts/{account_id}/start-again",
    operation_id="undoBankStart",
    summary="Take the start back, as long as nothing relies on it",
    status_code=204,
    responses=CONFLICT,
)
def post_start_again(uow: Prepares, clock: ClockDep, account_id: uuid.UUID) -> None:
    reconciling.undo_start(uow, clock, account_id)


# Reconciliations


def _figures(found: reconciling.Figures) -> BankFiguresView:
    parts = {
        name: PartView.model_validate(asdict(getattr(found, name)))
        for name in ("not_received", "not_paid", "only_in", "only_out")
    }
    return BankFiguresView(
        as_of=found.as_of,
        book_balance=found.book_balance,
        bank_balance=found.bank_balance,
        difference=found.difference,
        unexplained=found.unexplained,
        **parts,
    )


def _summaries(
    uow: SocietyUnitOfWork, rows: Sequence[Reconciliation]
) -> list[ReconciliationSummary]:
    names = names_of(uow, {who for row in rows for who in (row.created_by, row.completed_by)})
    return [
        ReconciliationSummary.model_validate(
            {
                "id": row.id,
                "bank_account_id": row.bank_account_id,
                "as_of": row.as_of,
                "status": row.status,
                "book_balance": row.book_balance,
                "bank_balance": row.bank_balance,
                "note": row.note,
                "reason": row.reason,
                "prepared_at": row.created_at,
                "prepared_by": names.get(row.created_by) if row.created_by else None,
                "prepared_by_me": row.created_by == uow.context.actor.user_id,
                "completed_at": row.completed_at,
                "completed_by": names.get(row.completed_by) if row.completed_by else None,
            }
        )
        for row in rows
    ]


def _reconciliation(
    uow: SocietyUnitOfWork, found: reconciling.ReconciliationShown
) -> ReconciliationView:
    return ReconciliationView(
        **_summaries(uow, [found.row])[0].model_dump(),
        figures=_figures(reconciling.stored_figures(found.row)),
        books_changed=found.books_changed,
    )


@router.get(
    "/bank-accounts/{account_id}/reconciliation",
    operation_id="getBankFigures",
    summary="The two balances of a day, and everything that lies between them",
)
def get_figures(
    uow: Reads, account_id: uuid.UUID, as_of: Annotated[Day, Query()]
) -> BankFiguresView:
    return _figures(reconciling.read_figures(uow, account_id, as_of))


@router.get(
    "/bank-accounts/{account_id}/reconciliations",
    operation_id="listReconciliations",
    summary="What was prepared and completed, the latest first",
)
def get_reconciliations(
    uow: Reads, account_id: uuid.UUID, cursor: Cursor = None, limit: Limit = 50
) -> ReconciliationList:
    page = reconciling.list_reconciliations(uow, account_id, cursor, limit)
    return ReconciliationList(
        items=_summaries(uow, [one.row for one in page.items]), next_cursor=page.next_cursor
    )


@router.post(
    "/bank-accounts/{account_id}/reconciliations",
    operation_id="submitReconciliation",
    summary="Hand in the reconciliation of a day for the treasurer",
    status_code=201,
    responses=CONFLICT,
)
def post_reconciliation(
    uow: Prepares, clock: ClockDep, account_id: uuid.UUID, body: ReconciliationInput
) -> ReconciliationView:
    row = reconciling.submit_reconciliation(uow, clock, account_id, body.as_of, body.note)
    return _reconciliation(uow, reconciling.show_reconciliation(uow, row))


@router.get(
    "/reconciliations/{reconciliation_id}",
    operation_id="getReconciliation",
    summary="One of them, with what was open on that day",
)
def get_reconciliation(uow: Reads, reconciliation_id: uuid.UUID) -> ReconciliationView:
    return _reconciliation(uow, reconciling.read_reconciliation(uow, reconciliation_id))


@router.post(
    "/reconciliations/{reconciliation_id}/withdraw",
    operation_id="withdrawReconciliation",
    summary="Take it back before anybody has decided",
    responses=CONFLICT,
)
def post_withdraw(
    uow: Prepares, clock: ClockDep, reconciliation_id: uuid.UUID
) -> ReconciliationView:
    row = reconciling.withdraw_reconciliation(uow, clock, reconciliation_id)
    return _reconciliation(uow, reconciling.show_reconciliation(uow, row))


@router.post(
    "/reconciliations/{reconciliation_id}/complete",
    operation_id="completeReconciliation",
    summary="Confirm it. Its matches can no longer be undone",
    responses=CONFLICT,
)
def post_complete(
    uow: Completes, clock: ClockDep, reconciliation_id: uuid.UUID
) -> ReconciliationView:
    row = reconciling.complete_reconciliation(uow, clock, reconciliation_id)
    return _reconciliation(uow, reconciling.show_reconciliation(uow, row))


@router.post(
    "/reconciliations/{reconciliation_id}/return",
    operation_id="returnReconciliation",
    summary="Send it back with a reason",
    responses=CONFLICT,
)
def post_return(
    uow: Completes, clock: ClockDep, reconciliation_id: uuid.UUID, body: ReconciliationReason
) -> ReconciliationView:
    row = reconciling.return_reconciliation(uow, clock, reconciliation_id, body.reason)
    return _reconciliation(uow, reconciling.show_reconciliation(uow, row))


@router.post(
    "/reconciliations/{reconciliation_id}/reopen",
    operation_id="reopenReconciliation",
    summary="Open the last completed one again, because a match was wrong",
    responses=CONFLICT,
)
def post_reopen(
    uow: Completes, clock: ClockDep, reconciliation_id: uuid.UUID, body: ReconciliationReason
) -> ReconciliationView:
    row = reconciling.reopen_reconciliation(uow, clock, reconciliation_id, body.reason)
    return _reconciliation(uow, reconciling.show_reconciliation(uow, row))
