"""The society's books: years, accounts, vouchers, the journal and statements."""

import uuid
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from typing import Annotated

from fastapi import Query, Response

from app.core.database import SocietyUnitOfWork
from app.core.fields import Cursor, Day, Limit, Search
from app.core.http import ClockDep, in_society, problem_responses, society_router
from app.modules.access.public import names_of
from app.modules.accounting.api.dependencies import AccountingDep, AccountingHttp
from app.modules.accounting.api.schemas import (
    AccountInput,
    AccountLedgerView,
    AccountList,
    AccountUpdate,
    AccountView,
    BalanceSheetView,
    DepositInput,
    DepositList,
    DepositUpdate,
    DepositView,
    EntryPage,
    EntryRef,
    EntrySummary,
    EntryView,
    ExaminedView,
    ExportInput,
    FundFigures,
    FundInput,
    FundList,
    FundStatementRow,
    FundStatementView,
    FundUpdate,
    FundView,
    IncomeStatementView,
    LedgerCheckList,
    LedgerCheckView,
    LedgerLineView,
    MoneyAccountRow,
    ReadinessView,
    ReasonInput,
    ReceiptsPaymentsView,
    ReversalInput,
    StartBooksInput,
    StatementRow,
    StatementSection,
    SubLedgerList,
    SubLedgerRow,
    TrialBalanceRow,
    TrialBalanceView,
    VoucherInput,
    VoucherPage,
    VoucherUpdate,
    VoucherView,
    YearList,
)
from app.modules.accounting.api.views import (
    account_view,
    examined_view,
    line_views,
    statement,
    voucher_summaries,
    voucher_view,
    year_list,
)
from app.modules.accounting.application.books import (
    AccountDetails,
    FundDetails,
    InvestmentDetails,
    InvestmentInBooks,
    add_account,
    add_fund,
    add_next_year,
    change_account,
    change_fund,
    list_investments,
    read_books,
    save_investment,
    start_books,
)
from app.modules.accounting.application.checks import check_books
from app.modules.accounting.application.common import (
    CLOSE_PERIOD,
    MANAGE_CHART,
    POST,
    PREPARE,
    PREPARE_CLOSE,
    READ_JOURNAL,
    READ_PERIODS,
    REVERSE,
    Books,
    CheckResult,
    sub_ledger_of,
)
from app.modules.accounting.application.exports import EXPORT, Span, export_books
from app.modules.accounting.application.periods import (
    ask_to_close,
    ask_to_reopen,
    closing_readiness,
    decide_request,
    list_years,
    open_period,
    resume,
    soft_close,
    withdraw_request,
)
from app.modules.accounting.application.reports import (
    Row,
    Section,
    account_ledger,
    balance_sheet,
    day_book,
    fund_statement,
    income_statement,
    read_entry,
    receipts_and_payments,
    sub_ledger_balances,
    totals_of,
    trial_balance,
)
from app.modules.accounting.application.vouchers import (
    SOURCE,
    VoucherDetails,
    examine,
    list_vouchers,
    post_voucher,
    prepare_reversal,
    read_voucher,
    reject_voucher,
    save_voucher,
    submit_voucher,
    withdraw_voucher,
)
from app.modules.accounting.domain.ledger import EntryType, Line, SubLedger
from app.modules.accounting.infrastructure.tables import Voucher
from app.shared.pagination import DEFAULT_PAGE_SIZE

router = society_router("accounting")
CONFLICT = problem_responses(409)

ReadsPeriods = Annotated[SocietyUnitOfWork, in_society(READ_PERIODS)]
PreparesClosing = Annotated[SocietyUnitOfWork, in_society(PREPARE_CLOSE)]
Closes = Annotated[SocietyUnitOfWork, in_society(CLOSE_PERIOD)]
ReadsBooks = Annotated[SocietyUnitOfWork, in_society(READ_JOURNAL)]
ManagesChart = Annotated[SocietyUnitOfWork, in_society(MANAGE_CHART)]
Prepares = Annotated[SocietyUnitOfWork, in_society(PREPARE)]
Posts = Annotated[SocietyUnitOfWork, in_society(POST)]

Since = Annotated[Day, Query(description="First day")]
Until = Annotated[Day, Query(description="Last day, in the same financial year")]
AsOf = Annotated[Day, Query(description="At the end of this day")]
OneFund = Annotated[uuid.UUID | None, Query(description="Only this fund")]


# Years and periods


@router.get("/financial-years", operation_id="listFinancialYears", summary="Years and their months")
def get_years(uow: ReadsPeriods) -> YearList:
    return year_list(uow, list_years(uow))


@router.post(
    "/books",
    status_code=204,
    operation_id="startBooks",
    summary="Start the books with a chart of accounts, funds and a first year",
    responses=CONFLICT,
)
def post_books(uow: ManagesChart, clock: ClockDep, body: StartBooksInput) -> None:
    start_books(uow, clock, body.chart, body.from_month)


@router.post(
    "/financial-years",
    status_code=204,
    operation_id="addFinancialYear",
    summary="Add the next year",
    responses=CONFLICT,
)
def post_year(uow: PreparesClosing, clock: ClockDep) -> None:
    add_next_year(uow, clock)


@router.post(
    "/accounting-periods/{period_id}/open",
    status_code=204,
    operation_id="openPeriod",
    summary="Allow posting. Months open in order, and adjustments once every month is closed",
    responses=CONFLICT,
)
def post_open(uow: PreparesClosing, clock: ClockDep, period_id: uuid.UUID) -> None:
    open_period(uow, clock, period_id)


@router.post(
    "/accounting-periods/{period_id}/soft-close",
    status_code=204,
    operation_id="softClosePeriod",
    summary="From now on only with a reason, and by those who may adjust",
    responses=CONFLICT,
)
def post_soft_close(uow: PreparesClosing, clock: ClockDep, period_id: uuid.UUID) -> None:
    soft_close(uow, clock, period_id)


@router.post(
    "/accounting-periods/{period_id}/resume",
    status_code=204,
    operation_id="resumePeriod",
    summary="Take a soft close back",
    responses=CONFLICT,
)
def post_resume(uow: Closes, clock: ClockDep, period_id: uuid.UUID) -> None:
    resume(uow, clock, period_id)


@router.get(
    "/accounting-periods/{period_id}/readiness",
    operation_id="getPeriodReadiness",
    summary="What to look at before closing",
)
def get_readiness(uow: ReadsPeriods, http: AccountingDep, period_id: uuid.UUID) -> ReadinessView:
    found = closing_readiness(uow, period_id, http.checks, http.notes)
    return ReadinessView(
        checks=_checks(found.checks),
        waiting_vouchers=found.waiting_vouchers,
        unidentified=found.unidentified,
        notes=_checks(found.notes),
    )


@router.post(
    "/accounting-periods/{period_id}/request-close",
    status_code=204,
    operation_id="requestPeriodClose",
    summary="Ask the treasurer to close it. With the adjustment period, the year closes for good",
    responses=CONFLICT,
)
def post_request_close(
    uow: PreparesClosing, clock: ClockDep, period_id: uuid.UUID, body: ReasonInput
) -> None:
    ask_to_close(uow, clock, period_id, body.reason)


@router.post(
    "/accounting-periods/{period_id}/request-reopen",
    status_code=204,
    operation_id="requestPeriodReopen",
    summary="Ask the chairman or secretary to reopen it",
    responses=CONFLICT,
)
def post_request_reopen(
    uow: Closes, clock: ClockDep, period_id: uuid.UUID, body: ReasonInput
) -> None:
    ask_to_reopen(uow, clock, period_id, body.reason)


@router.post(
    "/close-requests/{request_id}/approve",
    status_code=204,
    operation_id="approveCloseRequest",
    summary="Agree. It happens at once",
    responses=CONFLICT,
)
def post_approve_request(
    uow: ReadsPeriods,
    http: AccountingDep,
    clock: ClockDep,
    request_id: uuid.UUID,
    body: ReasonInput,
) -> None:
    decide_request(uow, clock, request_id, approve=True, reason=body.reason, more=http.checks)


@router.post(
    "/close-requests/{request_id}/reject",
    status_code=204,
    operation_id="rejectCloseRequest",
    summary="Refuse",
    responses=CONFLICT,
)
def post_reject_request(
    uow: ReadsPeriods,
    http: AccountingDep,
    clock: ClockDep,
    request_id: uuid.UUID,
    body: ReasonInput,
) -> None:
    decide_request(uow, clock, request_id, approve=False, reason=body.reason, more=http.checks)


@router.post(
    "/close-requests/{request_id}/withdraw",
    status_code=204,
    operation_id="withdrawCloseRequest",
    summary="Take your own request back",
    responses=CONFLICT,
)
def post_withdraw_request(uow: ReadsPeriods, clock: ClockDep, request_id: uuid.UUID) -> None:
    withdraw_request(uow, clock, request_id)


@router.get(
    "/ledger-check", operation_id="checkLedger", summary="Check the books against the rules"
)
def get_check(uow: ReadsBooks, http: AccountingDep) -> LedgerCheckList:
    return LedgerCheckList(items=_checks(check_books(uow, http.checks)))


def _checks(found: Sequence[CheckResult]) -> list[LedgerCheckView]:
    return [LedgerCheckView.model_validate(one) for one in found]


# Accounts


@router.get("/accounts", operation_id="listAccounts", summary="The chart of accounts")
def get_accounts(uow: ReadsBooks) -> AccountList:
    books = read_books(uow)
    return AccountList(items=[account_view(books, row) for row in books.accounts.values()])


@router.post(
    "/accounts",
    status_code=201,
    operation_id="createAccount",
    summary="Add an account or a heading",
    responses=CONFLICT,
)
def post_account(uow: ManagesChart, clock: ClockDep, body: AccountInput) -> AccountView:
    row = add_account(uow, clock, AccountDetails(**body.model_dump()))
    return account_view(Books(uow), row)


@router.put(
    "/accounts/{account_id}",
    operation_id="updateAccount",
    summary="Rename, move or retire an account. Its type never changes",
    responses=CONFLICT,
)
def put_account(
    uow: ManagesChart, clock: ClockDep, account_id: uuid.UUID, body: AccountUpdate
) -> AccountView:
    row = change_account(
        uow,
        clock,
        account_id,
        body.version,
        name=body.name,
        parent_id=body.parent_id,
        active=body.active,
    )
    return account_view(Books(uow), row)


@router.get(
    "/accounts/{account_id}/ledger",
    operation_id="getAccountLedger",
    summary="Every line of an account, with the balance after it",
)
def get_ledger(
    uow: ReadsBooks,
    http: AccountingDep,
    account_id: uuid.UUID,
    since: Since,
    until: Until,
    fund_id: OneFund = None,
    sub_ledger_id: Annotated[
        uuid.UUID | None, Query(description="Only this flat, person or deposit")
    ] = None,
    limit: Limit = DEFAULT_PAGE_SIZE,
    cursor: Cursor = None,
) -> AccountLedgerView:
    found = account_ledger(
        uow,
        account_id,
        since,
        until,
        fund_id=fund_id,
        sub_ledger_id=sub_ledger_id,
        limit=limit,
        cursor=cursor,
    )
    books = Books(uow)
    names = http.name_all(uow, [line.sub_ledger for line in found.lines])
    return AccountLedgerView(
        account=account_view(books, found.account),
        since=found.since,
        until=found.until,
        opening=found.opening,
        items=[
            LedgerLineView(
                line_id=line.line_id,
                entry_id=line.entry.id,
                number=line.entry.number,
                entry_date=line.entry.entry_date,
                narration=line.entry.narration,
                fund_name=books.funds[line.fund_id].name,
                sub_ledger_name=names.get(line.sub_ledger.id) if line.sub_ledger else None,
                debit=line.debit,
                credit=line.credit,
                balance=line.balance,
            )
            for line in found.lines
        ],
        debit=found.debit,
        credit=found.credit,
        closing=found.closing,
        next_cursor=found.next_cursor,
    )


@router.get(
    "/accounts/{account_id}/sub-ledgers",
    operation_id="listSubLedgers",
    summary="Who or what a control account consists of",
)
def get_sub_ledgers(
    uow: ReadsBooks, http: AccountingDep, account_id: uuid.UUID, as_of: AsOf
) -> SubLedgerList:
    found = sub_ledger_balances(uow, account_id, as_of)
    names = http.name_all(uow, [row.sub_ledger for row in found.rows])
    rows = [
        SubLedgerRow(
            id=row.sub_ledger.id,
            kind=row.sub_ledger.kind,
            name=names.get(row.sub_ledger.id, ""),
            balance=row.balance,
        )
        for row in found.rows
    ]
    return SubLedgerList(
        as_of=as_of, items=sorted(rows, key=lambda row: row.name.lower()), total=found.total
    )


# Funds and deposits


@router.get("/funds", operation_id="listFunds", summary="The society's funds")
def get_funds(uow: ReadsBooks) -> FundList:
    return FundList(items=[FundView.model_validate(row) for row in read_books(uow).funds.values()])


@router.post(
    "/funds",
    status_code=201,
    operation_id="createFund",
    summary="Add a fund together with its balance account",
    responses=CONFLICT,
)
def post_fund(uow: ManagesChart, clock: ClockDep, body: FundInput) -> FundView:
    new = FundDetails(**body.model_dump(exclude={"account_code"}))
    return FundView.model_validate(add_fund(uow, clock, new, body.account_code))


@router.put(
    "/funds/{fund_id}",
    operation_id="updateFund",
    summary="Change a fund, or how it is shown",
    responses=CONFLICT,
)
def put_fund(uow: ManagesChart, clock: ClockDep, fund_id: uuid.UUID, body: FundUpdate) -> FundView:
    new = FundDetails(**body.model_dump(exclude={"version", "active"}))
    return FundView.model_validate(
        change_fund(uow, clock, fund_id, body.version, new, active=body.active)
    )


@router.get("/deposits", operation_id="listDeposits", summary="Fixed deposits and what is in them")
def get_deposits(uow: ReadsBooks) -> DepositList:
    return DepositList(items=[_deposit(one) for one in list_investments(uow)])


@router.post(
    "/deposits",
    status_code=201,
    operation_id="createDeposit",
    summary="Record a certificate. A voucher then moves the money",
    responses=CONFLICT,
)
def post_deposit(uow: ManagesChart, clock: ClockDep, body: DepositInput) -> DepositView:
    row = save_investment(uow, clock, InvestmentDetails(**body.model_dump()))
    return _deposit(InvestmentInBooks(row, row.principal * 0))


@router.put(
    "/deposits/{deposit_id}",
    operation_id="updateDeposit",
    summary="Correct a certificate",
    responses=CONFLICT,
)
def put_deposit(
    uow: ManagesChart, clock: ClockDep, deposit_id: uuid.UUID, body: DepositUpdate
) -> None:
    new = InvestmentDetails(**body.model_dump(exclude={"version"}))
    save_investment(uow, clock, new, deposit_id, body.version)


def _deposit(found: InvestmentInBooks) -> DepositView:
    row = found.investment
    return DepositView(
        id=row.id,
        version=row.version,
        fund_id=row.fund_id,
        bank=row.bank,
        reference=row.reference,
        principal=row.principal,
        rate=f"{row.rate.normalize():f}",
        starts_on=row.starts_on,
        matures_on=row.matures_on,
        interest=row.interest,
        in_books=found.in_books,
    )


# Vouchers


@router.get("/vouchers", operation_id="listVouchers", summary="Vouchers in one state, newest first")
def get_vouchers(
    uow: ReadsBooks,
    status: Annotated[
        str, Query(pattern="^(draft|submitted|posted|withdrawn)$", description="Which ones")
    ] = "submitted",
    limit: Limit = DEFAULT_PAGE_SIZE,
    cursor: Cursor = None,
) -> VoucherPage:
    page = list_vouchers(uow, status, limit=limit, cursor=cursor)
    return VoucherPage(items=voucher_summaries(uow, page.items), next_cursor=page.next_cursor)


@router.post(
    "/voucher-previews",
    operation_id="previewVoucher",
    summary="What a voucher would post, and what is still wrong with it. Saves nothing",
    responses=CONFLICT,
)
def post_preview(uow: ReadsBooks, http: AccountingDep, body: VoucherInput) -> ExaminedView:
    details = _details(body)
    found = examine(uow, details)
    return examined_view(uow, http, Books(uow), found, len(details.lines))


def _details(body: VoucherInput) -> VoucherDetails:
    return VoucherDetails(
        EntryType(body.entry_type),
        body.entry_date,
        body.narration,
        body.reference,
        body.reason,
        [line.as_line() for line in body.lines],
    )


def _shown(uow: SocietyUnitOfWork, http: AccountingHttp, row: Voucher) -> VoucherView:
    return voucher_view(uow, http, read_voucher(uow, row.id))


@router.post(
    "/vouchers",
    status_code=201,
    operation_id="createVoucher",
    summary="Prepare a voucher. It stays a draft until it is handed in",
    responses=CONFLICT,
)
def post_new_voucher(
    uow: Prepares, http: AccountingDep, clock: ClockDep, body: VoucherInput
) -> VoucherView:
    return _shown(uow, http, save_voucher(uow, clock, _details(body)))


@router.get("/vouchers/{voucher_id}", operation_id="getVoucher", summary="One voucher")
def get_voucher(uow: ReadsBooks, http: AccountingDep, voucher_id: uuid.UUID) -> VoucherView:
    return voucher_view(uow, http, read_voucher(uow, voucher_id))


@router.put(
    "/vouchers/{voucher_id}",
    operation_id="updateVoucher",
    summary="Change a draft",
    responses=CONFLICT,
)
def put_voucher(
    uow: Prepares,
    http: AccountingDep,
    clock: ClockDep,
    voucher_id: uuid.UUID,
    body: VoucherUpdate,
) -> VoucherView:
    return _shown(uow, http, save_voucher(uow, clock, _details(body), voucher_id, body.version))


@router.post(
    "/vouchers/{voucher_id}/submit",
    operation_id="submitVoucher",
    summary="Hand it in for approval",
    responses=CONFLICT,
)
def post_submit(
    uow: Prepares, http: AccountingDep, clock: ClockDep, voucher_id: uuid.UUID
) -> VoucherView:
    return _shown(uow, http, submit_voucher(uow, clock, voucher_id))


@router.post(
    "/vouchers/{voucher_id}/withdraw",
    operation_id="withdrawVoucher",
    summary="Take it back for changes, or drop a draft",
    responses=CONFLICT,
)
def post_withdraw(
    uow: Prepares, http: AccountingDep, clock: ClockDep, voucher_id: uuid.UUID
) -> VoucherView:
    return _shown(uow, http, withdraw_voucher(uow, clock, voucher_id))


@router.post(
    "/vouchers/{voucher_id}/post",
    operation_id="postVoucher",
    summary="Approve it and post it to the journal, for good",
    responses=CONFLICT,
)
def post_post(
    uow: Posts, http: AccountingDep, clock: ClockDep, voucher_id: uuid.UUID
) -> VoucherView:
    return _shown(uow, http, post_voucher(uow, clock, voucher_id))


@router.post(
    "/vouchers/{voucher_id}/reject",
    operation_id="rejectVoucher",
    summary="Send it back with a reason",
    responses=CONFLICT,
)
def post_reject(
    uow: Posts, http: AccountingDep, clock: ClockDep, voucher_id: uuid.UUID, body: ReasonInput
) -> VoucherView:
    return _shown(uow, http, reject_voucher(uow, clock, voucher_id, body.reason))


# The journal


@router.get("/journal-entries", operation_id="listJournalEntries", summary="The day book")
def get_entries(
    uow: ReadsBooks,
    since: Annotated[date | None, Query()] = None,
    until: Annotated[date | None, Query()] = None,
    q: Search = None,
    limit: Limit = DEFAULT_PAGE_SIZE,
    cursor: Cursor = None,
) -> EntryPage:
    found = day_book(uow, since=since, until=until, search=q, limit=limit, cursor=cursor)
    return EntryPage(
        items=[
            EntrySummary(
                id=row.id,
                number=row.number,
                entry_type=row.entry_type,
                entry_date=row.entry_date,
                narration=row.narration,
                reference=row.reference,
                total=found.totals[row.id],
                reversed=row.id in found.reversed_ids,
            )
            for row in found.entries
        ],
        next_cursor=found.next_cursor,
    )


@router.get("/journal-entries/{entry_id}", operation_id="getJournalEntry", summary="One entry")
def get_entry(uow: ReadsBooks, http: AccountingDep, entry_id: uuid.UUID) -> EntryView:
    found = read_entry(uow, entry_id)
    row = found.entry
    names = names_of(uow, {row.prepared_by, row.posted_by})
    lines = [
        Line(
            line.account_id,
            line.fund_id,
            line.debit,
            line.credit,
            sub_ledger_of(line.sub_ledger_kind, line.sub_ledger_id),
            line.cost_centre_id,
        )
        for line in found.lines
    ]
    correctable = row.source_type == SOURCE and row.entry_type not in (
        EntryType.REVERSAL,
        EntryType.AUDIT_ADJUSTMENT,
    )
    return EntryView(
        id=row.id,
        number=row.number,
        entry_type=row.entry_type,
        entry_date=row.entry_date,
        narration=row.narration,
        reference=row.reference,
        total=totals_of(uow, [row])[row.id],
        reversed=found.reversed_by is not None,
        reason=row.reason,
        source_type=row.source_type,
        reversible=correctable and found.reversed_by is None,
        reversed_by=EntryRef.model_validate(found.reversed_by) if found.reversed_by else None,
        reverses=EntryRef.model_validate(found.reverses) if found.reverses else None,
        in_adjustment_period=found.period.kind == "adjustment",
        prepared_by=names.get(row.prepared_by) if row.prepared_by else None,
        posted_by=names.get(row.posted_by) if row.posted_by else None,
        posted_at=row.posted_at,
        lines=line_views(uow, http, Books(uow), lines),
    )


@router.post(
    "/journal-entries/{entry_id}/reversal",
    status_code=201,
    operation_id="reverseJournalEntry",
    summary="Prepare the entry that takes this one back. The treasurer then posts it",
    responses=CONFLICT,
)
def post_reversal(
    uow: Annotated[SocietyUnitOfWork, in_society(REVERSE)],
    http: AccountingDep,
    clock: ClockDep,
    entry_id: uuid.UUID,
    body: ReversalInput,
) -> VoucherView:
    return _shown(uow, http, prepare_reversal(uow, clock, entry_id, body.entry_date, body.reason))


# Statements


def _row(row: Row) -> StatementRow:
    return StatementRow.model_validate(row)


def _sections(found: Sequence[Section]) -> list[StatementSection]:
    return [StatementSection.model_validate(section) for section in found]


@router.get(
    "/reports/trial-balance", operation_id="getTrialBalance", summary="Every account on one day"
)
def get_trial_balance(
    uow: ReadsBooks,
    clock: ClockDep,
    as_of: AsOf,
    fund_id: OneFund = None,
    adjustments: Annotated[bool, Query(description="With the auditor's adjustments")] = True,
) -> TrialBalanceView:
    found = trial_balance(uow, as_of, fund_id, adjustments=adjustments)
    return TrialBalanceView(
        **statement(found, clock),
        as_of=as_of,
        rows=[
            TrialBalanceRow(
                account_id=row.account.id,
                code=row.account.code,
                name=row.account.name,
                type=row.account.type,
                debit=row.debit,
                credit=row.credit,
            )
            for row in found.rows
        ],
        earlier_surplus=found.earlier_surplus,
        debit=found.debit,
        credit=found.credit,
    )


@router.get(
    "/reports/income-expenditure",
    operation_id="getIncomeStatement",
    summary="Income and expenditure, beside the same days a year earlier",
)
def get_income_statement(
    uow: ReadsBooks, clock: ClockDep, since: Since, until: Until, fund_id: OneFund = None
) -> IncomeStatementView:
    found = income_statement(uow, since, until, fund_id)
    return IncomeStatementView(
        **statement(found, clock),
        since=since,
        until=until,
        income=_sections(found.income),
        expenses=_sections(found.expenses),
        total_income=_row(found.total_income),
        total_expenses=_row(found.total_expenses),
        surplus=_row(found.surplus),
    )


@router.get("/reports/balance-sheet", operation_id="getBalanceSheet", summary="Balance sheet")
def get_balance_sheet(uow: ReadsBooks, clock: ClockDep, as_of: AsOf) -> BalanceSheetView:
    found = balance_sheet(uow, as_of)
    return BalanceSheetView(
        **statement(found, clock),
        as_of=as_of,
        assets=_sections(found.assets),
        liabilities=_sections(found.liabilities),
        funds=_sections(found.funds),
        surplus_this_year=_row(found.surplus_this_year),
        surplus_earlier=_row(found.surplus_earlier),
        total_assets=_row(found.total_assets),
        total_liabilities_and_funds=_row(found.total_liabilities_and_funds),
    )


@router.get(
    "/reports/receipts-payments",
    operation_id="getReceiptsPayments",
    summary="What came into cash and bank, and what went out",
)
def get_receipts_payments(
    uow: ReadsBooks, clock: ClockDep, since: Since, until: Until
) -> ReceiptsPaymentsView:
    found = receipts_and_payments(uow, since, until)
    return ReceiptsPaymentsView(
        **statement(found, clock),
        since=since,
        until=until,
        money=[
            MoneyAccountRow(
                account_id=row.account.id,
                code=row.account.code,
                name=row.account.name,
                opening=row.opening,
                closing=row.closing,
            )
            for row in found.money
        ],
        opening=found.opening,
        receipts=_sections(found.receipts),
        total_receipts=found.total_receipts,
        payments=_sections(found.payments),
        total_payments=found.total_payments,
        closing=found.closing,
    )


@router.get(
    "/reports/funds",
    operation_id="getFundStatement",
    summary="What each fund got and spent, and where its money is",
)
def get_fund_statement(
    uow: ReadsBooks, clock: ClockDep, since: Since, until: Until
) -> FundStatementView:
    found = fund_statement(uow, since, until)
    names = FundFigures.model_fields

    def figures(row: object) -> dict[str, object]:
        return {name: getattr(row, name) for name in names}

    return FundStatementView(
        **statement(found, clock),
        since=since,
        until=until,
        rows=[
            FundStatementRow(fund_id=row.fund.id, name=row.fund.name, **figures(row))
            for row in found.rows
        ],
        total=FundFigures(**figures(found.total)) if found.total else None,
    )


# Export


_BINARY = {"schema": {"type": "string", "format": "binary"}}


@router.post(
    "/book-exports",
    operation_id="exportBooks",
    summary="The books as files, for an accountant or auditor. Needs a fresh second factor",
    response_class=Response,
    responses={
        **CONFLICT,
        200: {
            "description": "One file, or all of them in an archive",
            "content": {"text/csv": _BINARY, "application/zip": _BINARY},
        },
    },
)
def post_export(
    uow: Annotated[SocietyUnitOfWork, in_society(EXPORT)],
    http: AccountingDep,
    clock: ClockDep,
    body: ExportInput,
) -> Response:
    def name_all(found: Iterable[SubLedger | None]) -> Mapping[uuid.UUID, str]:
        return http.name_all(uow, found)

    made = export_books(uow, clock, Span(body.start, body.end), body.file, http.files, name_all)
    return Response(
        made.content,
        media_type=made.content_type,
        headers={"Content-Disposition": f'attachment; filename="{made.name}"'},
    )
