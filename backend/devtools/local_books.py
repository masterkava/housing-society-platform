"""Puts the example year into one local society, up to today, with some work left to do."""

import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import date, timedelta

from app.core.clock import Clock
from app.core.context import Actor, SocietyContext
from app.core.database import Database, SocietyUnitOfWork
from app.entrypoints.composition import build_access
from app.modules.accounting.application.common import years_of
from app.modules.accounting.application.periods import ask_to_close
from app.modules.accounting.application.vouchers import VoucherDetails, save_voucher
from app.modules.accounting.domain.ledger import EntryType
from app.modules.identity.infrastructure.tables import UserSession
from app.modules.identity.public import ContactVault
from app.shared.dates import india_date
from devtools.example_year import ExampleBooks, G, Written, lines_of
from devtools.local_bank import ExampleBank
from devtools.local_bills import ExampleBills, bill_months
from devtools.local_expenses import ExampleExpenses


def keep_example_books(
    society_side: Database,
    identity_side: Database,
    clock: Clock,
    society_id: uuid.UUID,
    people: Mapping[str, uuid.UUID],
    vault: ContactVault,
    let_in: Callable[[SocietyUnitOfWork], None],
) -> None:
    """`people` holds the accountant, treasurer and chairman. `let_in` gives owners their sign-in
    before the first bill, so that they are told about it. Does nothing if there are books already.
    """
    now = clock.now()
    # Posting asks for a recent second factor. These sessions end when the books are written.
    sessions = {role: uuid.uuid7() for role in people}
    with identity_side.transaction() as session:
        session.add_all(
            UserSession(
                id=sessions[role],
                user_account_id=user_id,
                client="web",
                device_label="local seed",
                created_at=now,
                second_factor_at=now,
                last_used_at=now,
                expires_at=now + timedelta(hours=1),
            )
            for role, user_id in people.items()
        )
    access = build_access(clock)

    @contextmanager
    def as_(role: str) -> Iterator[SocietyUnitOfWork]:
        actor = Actor(people[role], sessions[role])
        with society_side.society_transaction(
            SocietyContext(society_id, actor, "local-seed"), access
        ) as uow:
            yield uow

    with as_("accountant") as uow:
        started = bool(years_of(uow))
    if not started:
        _write(ExampleBooks(as_, clock, vault), india_date(now), let_in)
    with identity_side.transaction() as session:
        for session_id in sessions.values():
            row = session.get_one(UserSession, session_id)
            row.ended_at, row.end_reason = clock.now(), "signed_out"


def _write(example: ExampleBooks, today: date, let_in: Callable[[SocietyUnitOfWork], None]) -> None:
    example.start()
    with example.as_("accountant") as uow:
        let_in(uow)
    example.bring_old_balances()
    # The example has no more than its own year.
    day = min(today, date(2027, 2, 28))
    if day < date(2026, 4, 1):
        return
    example.write(day, billed_from=bill_months(day)[0])
    example.open_month_of(day)
    ExampleBills(example, day).write()
    ExampleExpenses(example, day).write()
    ExampleBank(example, day).write()
    month = (day.year - 2026) * 12 + day.month - 3
    for number in range(1, month - 3):
        example.close(number)
    with example.as_("accountant") as uow:
        if month > 3:
            ask_to_close(
                uow, example.clock, example.period(uow, month - 3), "Everything of this month is in"
            )
        save_voucher(
            uow,
            example.clock,
            VoucherDetails(
                EntryType.ORDINARY,
                day,
                "Lift maintenance, the bill is still to come",
                None,
                None,
                lines_of(uow, (("5050", G, "9500"),)),
            ),
        )
    example.prepare(
        Written(
            day,
            "New lights for the staircase",
            (("5060", G, "4860"), ("1010", G, "-4860")),
            "INV-342",
        )
    )
