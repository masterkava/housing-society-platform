"""Opening and closing months, and closing a year for good."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, PermissionDenied
from app.core.records import get_row
from app.modules.accounting.application.balances import balances
from app.modules.accounting.application.checks import content_of, run_checks
from app.modules.accounting.application.common import (
    CLOSE_PERIOD,
    CONFIRM_REOPENING,
    PREPARE_CLOSE,
    READ_PERIODS,
    Books,
    CheckResult,
    ClosingNote,
    LedgerCheck,
    audit,
    periods_of,
    years_of,
)
from app.modules.accounting.application.posting import Posting, post
from app.modules.accounting.application.vouchers import SecondPersonNeeded, waiting_in
from app.modules.accounting.domain.charts import SystemKey
from app.modules.accounting.domain.ledger import (
    OF_ONE_YEAR,
    EntryType,
    PeriodStatus,
    closing_lines,
)
from app.modules.accounting.infrastructure.tables import (
    CloseRequest,
    FinancialYear,
    Period,
    PeriodSnapshot,
    PeriodSnapshotBalance,
)
from app.modules.identity.public import require_recent_second_factor
from app.shared.identifiers import new_id


class PeriodStep(Conflict):
    code = "accounting.period_step"
    title = "This period is not in a state that allows this"


class EarlierPeriodOpen(Conflict):
    code = "accounting.earlier_period_open"
    title = "An earlier period has to come first"


class RequestNotOpen(Conflict):
    code = "accounting.request_not_open"
    title = "This was decided or withdrawn in the meantime"


class AlreadyRequested(Conflict):
    code = "accounting.already_requested"
    title = "Somebody has asked for this already"


class BooksDoNotAgree(Conflict):
    code = "accounting.books_do_not_agree"
    title = "The check of the books found a difference. Clear it up before closing"


# Reading


@dataclass(frozen=True)
class YearShown:
    year: FinancialYear
    periods: Sequence[Period]


@dataclass(frozen=True)
class YearsShown:
    years: Sequence[YearShown]
    # The open ones, and the latest that were decided.
    requests: Sequence[CloseRequest]


def list_years(uow: SocietyUnitOfWork) -> YearsShown:
    uow.authorise(READ_PERIODS)
    years = [YearShown(year, periods_of(uow, year.id)) for year in years_of(uow)]
    requests = uow.session.scalars(
        select(CloseRequest)
        .where(CloseRequest.society_id == uow.society_id)
        .order_by((CloseRequest.status == "proposed").desc(), CloseRequest.id.desc())
        .limit(30)
    ).all()
    return YearsShown(years, requests)


@dataclass(frozen=True)
class Readiness:
    """What somebody should look at before closing. The checks stop it, the rest only warns."""

    checks: Sequence[CheckResult]
    waiting_vouchers: int
    unidentified: str | None
    notes: Sequence[CheckResult]


def closing_readiness(
    uow: SocietyUnitOfWork,
    period_id: uuid.UUID,
    more: Sequence[LedgerCheck],
    notes: Sequence[ClosingNote] = (),
) -> Readiness:
    uow.authorise(READ_PERIODS)
    period = get_row(uow, Period, period_id)
    unidentified = Books(uow).system[SystemKey.UNIDENTIFIED_RECEIPTS].id
    left = sum(
        moved.credit - moved.debit
        for (account, _), moved in balances(uow, until=period.ends_on).items()
        if account == unidentified
    )
    return Readiness(
        run_checks(uow, more),
        waiting_in(uow, period),
        f"{left:.2f}" if left else None,
        [note(uow, period.ends_on) for note in notes],
    )


# Steps of one person


def open_period(uow: SocietyUnitOfWork, clock: Clock, period_id: uuid.UUID) -> None:
    """Months open one after the other. The adjustment period opens when all months are closed."""
    uow.authorise(PREPARE_CLOSE)
    uow.lock("accounting-periods")
    period = _in_state(uow, period_id, PeriodStatus.FUTURE)
    if period.kind == "adjustment":
        if any(one.status != PeriodStatus.CLOSED for one in _months(uow, period.year_id)):
            raise EarlierPeriodOpen
    elif any(one.status == PeriodStatus.FUTURE for one in _months_before(uow, period)):
        raise EarlierPeriodOpen
    _move(uow, clock, period, PeriodStatus.OPEN)


def soft_close(uow: SocietyUnitOfWork, clock: Clock, period_id: uuid.UUID) -> None:
    uow.authorise(PREPARE_CLOSE)
    _move(uow, clock, _in_state(uow, period_id, PeriodStatus.OPEN), PeriodStatus.SOFT_CLOSED)


def resume(uow: SocietyUnitOfWork, clock: Clock, period_id: uuid.UUID) -> None:
    """Opens a soft closed period for everybody again."""
    uow.authorise(CLOSE_PERIOD)
    _move(uow, clock, _in_state(uow, period_id, PeriodStatus.SOFT_CLOSED), PeriodStatus.OPEN)


# Steps that need two


def ask_to_close(
    uow: SocietyUnitOfWork, clock: Clock, period_id: uuid.UUID, reason: str
) -> CloseRequest:
    """For the adjustment period this means the whole year."""
    uow.authorise(PREPARE_CLOSE)
    period = _in_state(uow, period_id, PeriodStatus.OPEN, PeriodStatus.SOFT_CLOSED)
    _require_earlier_closed(uow, period)
    kind = "close_year" if period.kind == "adjustment" else "close_period"
    return _ask(uow, clock, kind, period, reason)


def ask_to_reopen(
    uow: SocietyUnitOfWork, clock: Clock, period_id: uuid.UUID, reason: str
) -> CloseRequest:
    uow.authorise(CLOSE_PERIOD)
    period = _in_state(uow, period_id, PeriodStatus.CLOSED)
    if get_row(uow, FinancialYear, period.year_id).status == "closed":
        raise PeriodStep
    return _ask(uow, clock, "reopen_period", period, reason)


def _ask(
    uow: SocietyUnitOfWork, clock: Clock, kind: str, period: Period, reason: str
) -> CloseRequest:
    if uow.session.scalar(
        select(CloseRequest.id).where(
            CloseRequest.society_id == uow.society_id,
            CloseRequest.period_id == period.id,
            CloseRequest.status == "proposed",
        )
    ):
        raise AlreadyRequested
    row = CloseRequest(
        id=new_id(),
        society_id=uow.society_id,
        kind=kind,
        year_id=period.year_id,
        period_id=period.id,
        status="proposed",
        reason=reason,
        created_at=clock.now(),
        created_by=uow.context.actor.user_id,
    )
    uow.session.add(row)
    uow.session.flush()
    audit(uow, clock, f"{kind}.requested", "period", period.id, _name(period), reason)
    return row


def withdraw_request(uow: SocietyUnitOfWork, clock: Clock, request_id: uuid.UUID) -> None:
    """By the person who asked."""
    uow.authorise(READ_PERIODS)
    row = _open_request(uow, request_id)
    if row.created_by != uow.context.actor.user_id:
        raise PermissionDenied
    row.status = "withdrawn"
    audit(uow, clock, f"{row.kind}.withdrawn", "period", row.period_id)


def decide_request(
    uow: SocietyUnitOfWork,
    clock: Clock,
    request_id: uuid.UUID,
    *,
    approve: bool,
    reason: str,
    more: Sequence[LedgerCheck],
) -> None:
    """The treasurer agrees to closing, and the chairman or secretary to reopening."""
    uow.authorise(READ_PERIODS)
    row = _open_request(uow, request_id)
    uow.authorise(CONFIRM_REOPENING if row.kind == "reopen_period" else CLOSE_PERIOD)
    if row.created_by == uow.context.actor.user_id:
        raise SecondPersonNeeded
    if approve:
        require_recent_second_factor(uow, clock)
        _carry_out(uow, clock, row, reason, more)
    row.status = "approved" if approve else "rejected"
    row.decided_at, row.decided_by = clock.now(), uow.context.actor.user_id
    row.decision_reason = reason
    uow.session.flush()
    what = "approved" if approve else "rejected"
    audit(uow, clock, f"{row.kind}.{what}", "period", row.period_id, reason=reason)


def _carry_out(
    uow: SocietyUnitOfWork,
    clock: Clock,
    row: CloseRequest,
    reason: str,
    more: Sequence[LedgerCheck],
) -> None:
    uow.lock("accounting-periods")
    if row.kind == "reopen_period":
        period = _in_state(uow, row.period_id, PeriodStatus.CLOSED)
        # Whoever opened the adjustment period relied on closed months.
        if any(
            one.kind == "adjustment" and one.status != PeriodStatus.FUTURE
            for one in periods_of(uow, period.year_id)
        ):
            raise PeriodStep
        _snapshot(uow, period).superseded_at = clock.now()
        _move(uow, clock, period, PeriodStatus.SOFT_CLOSED)
        return
    period = _in_state(uow, row.period_id, PeriodStatus.OPEN, PeriodStatus.SOFT_CLOSED)
    _require_earlier_closed(uow, period)
    if not all(check.ok for check in run_checks(uow, more)):
        raise BooksDoNotAgree
    if row.kind == "close_year":
        _post_closing_entry(uow, clock, row, reason)
    _keep_snapshot(uow, clock, period)
    _move(uow, clock, period, PeriodStatus.CLOSED)
    if row.kind == "close_year":
        year = get_row(uow, FinancialYear, row.year_id, lock=True)
        year.status, year.closed_at = "closed", clock.now()
        year.closed_by = uow.context.actor.user_id
        uow.session.flush()


def _post_closing_entry(
    uow: SocietyUnitOfWork, clock: Clock, row: CloseRequest, reason: str
) -> None:
    """Carries the year's income and expenses to the balance of each fund."""
    books, year = Books(uow), get_row(uow, FinancialYear, row.year_id)
    of_the_year = {
        key: moved.net
        for key, moved in sorted(
            balances(uow, year_id=year.id).items(), key=lambda item: books.accounts[item[0][0]].code
        )
        if books.accounts[key[0]].type in OF_ONE_YEAR
    }
    lines = closing_lines(
        of_the_year, {fund.id: fund.balance_account_id for fund in books.funds.values()}
    )
    if not lines:
        return
    post(
        uow,
        clock,
        Posting(
            entry_type=EntryType.CLOSING,
            entry_date=year.ends_on,
            narration=f"Income and expenses of {year.label} carried to the funds",
            lines=lines,
            source_type="accounting.financial_year",
            source_id=year.id,
            purpose="close",
            prepared_by=row.created_by,
            reason=reason,
        ),
    )


def _keep_snapshot(uow: SocietyUnitOfWork, clock: Clock, period: Period) -> None:
    content = content_of(uow, period)
    row = PeriodSnapshot(
        id=new_id(),
        society_id=uow.society_id,
        period_id=period.id,
        entry_count=content.entry_count,
        digest=content.digest,
        closed_at=clock.now(),
        closed_by=uow.context.actor.user_id,
    )
    uow.session.add(row)
    uow.session.flush()
    uow.session.add_all(
        PeriodSnapshotBalance(
            id=new_id(),
            society_id=uow.society_id,
            snapshot_id=row.id,
            account_id=account_id,
            fund_id=fund_id,
            debit=moved.debit,
            credit=moved.credit,
        )
        for (account_id, fund_id), moved in balances(uow, period_id=period.id).items()
    )
    uow.session.flush()
    # The audit record is a second copy, in a table that only grows.
    audit(uow, clock, "period.digest", "period", period.id, {"digest": content.digest})


def _snapshot(uow: SocietyUnitOfWork, period: Period) -> PeriodSnapshot:
    return uow.session.scalars(
        select(PeriodSnapshot).where(
            PeriodSnapshot.society_id == uow.society_id,
            PeriodSnapshot.period_id == period.id,
            PeriodSnapshot.superseded_at.is_(None),
        )
    ).one()


# Helpers


def _open_request(uow: SocietyUnitOfWork, request_id: uuid.UUID) -> CloseRequest:
    row = get_row(uow, CloseRequest, request_id, lock=True)
    if row.status != "proposed":
        raise RequestNotOpen
    return row


def _in_state(uow: SocietyUnitOfWork, period_id: uuid.UUID, *allowed: PeriodStatus) -> Period:
    """Waits for everybody who is posting to this period at the moment."""
    period = get_row(uow, Period, period_id, lock=True)
    if period.status not in allowed:
        raise PeriodStep
    return period


def _months(uow: SocietyUnitOfWork, year_id: uuid.UUID) -> list[Period]:
    return [one for one in periods_of(uow, year_id) if one.kind == "month"]


def _months_before(uow: SocietyUnitOfWork, period: Period) -> Sequence[Period]:
    return uow.session.scalars(
        select(Period).where(
            Period.society_id == uow.society_id,
            Period.kind == "month",
            Period.starts_on < period.starts_on,
        )
    ).all()


def _require_earlier_closed(uow: SocietyUnitOfWork, period: Period) -> None:
    """Closing goes in order. The final close of a year also needs the years before it."""
    months = uow.session.scalars(
        select(Period.id).where(
            Period.society_id == uow.society_id,
            Period.kind == "month",
            Period.status != PeriodStatus.CLOSED,
            # The adjustment period is the last day of the last month, so that month counts too.
            Period.starts_on < period.starts_on,
        )
    ).first()
    years = period.kind == "adjustment" and any(
        one.status == "open" and one.ends_on < period.starts_on for one in years_of(uow)
    )
    if months or years:
        raise EarlierPeriodOpen


def _move(uow: SocietyUnitOfWork, clock: Clock, period: Period, status: PeriodStatus) -> None:
    period.status = status
    uow.session.flush()
    audit(uow, clock, f"period.{status}", "period", period.id, _name(period))


def _name(period: Period) -> dict[str, str]:
    return {"period": "adjustment" if period.kind == "adjustment" else str(period.starts_on)}
