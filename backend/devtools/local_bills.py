"""Bills the local society for the last three months, with payments of every kind and some work
left to do. The month of a payment has to be open, so this runs after the books are written."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

from app.core.database import SocietyUnitOfWork
from app.core.events import Received
from app.modules.accounting.public import Books, add_months
from app.modules.billing.application.accounts import list_accounts, read_account
from app.modules.billing.application.adjustments import AdjustmentDetails, prepare_adjustment
from app.modules.billing.application.runs import (
    BillBatchDue,
    BillIssuer,
    RunDetails,
    approve_run,
    prepare_run,
    submit_run,
)
from app.modules.billing.application.settings import (
    ChargePolicyDetails,
    HeadDetails,
    PolicyDetails,
    add_charge_policy,
    save_head,
    save_policy,
)
from app.modules.billing.domain.charges import AppliesTo, Fixed, Per, Purpose, Rule, Shared
from app.modules.billing.domain.settling import Order
from app.modules.billing.infrastructure.tables import BillRun
from app.modules.payments.application.recording import (
    Bounce,
    NewPayment,
    Share,
    bounce_cheque,
    clear_cheque,
    record_payment,
)
from devtools.example_year import OPENS, SINKING, ExampleBooks, G

BANK, CASH = "1020", "1010"
MEETING = "General meeting of 28 March 2026"


def bill_months(day: date) -> list[date]:
    """The month of that day and the two before it, as far as there are books."""
    first = day.replace(day=1)
    return [month for ago in (2, 1, 0) if (month := add_months(first, -ago)) >= OPENS]


class ExampleBills:
    def __init__(self, example: ExampleBooks, today: date) -> None:
        self._example = example
        self._clock = example.clock
        self._today = today

    def write(self) -> None:
        self._settings()
        months = bill_months(self._today)
        for place, month in enumerate(months):
            self._issue(month)
            self._payments(month, latest=place == len(months) - 1)
        self._work_to_do(add_months(months[-1], 1))

    def _settings(self) -> None:
        with self._example.as_("accountant") as uow:
            save_policy(
                uow,
                self._clock,
                PolicyDetails(
                    starts_on=OPENS,
                    months=1,
                    due_days=14,
                    grace_days=0,
                    interest_percent=Decimal(12),
                    settling_order=Order.PRINCIPAL_FIRST,
                    round_to_rupee=False,
                    gst_method=None,
                    bounce_charge=Decimal(250),
                    payment_note="Pay to Green Park, account 000111222333 at Invented Bank."
                    " Name your flat.",
                    decision=MEETING,
                ),
            )
            books = Books(uow)
            funds = {fund.name: fund.id for fund in books.funds.values()}
            income = next(one.id for one in books.accounts.values() if one.code == "4010")
            charges: tuple[tuple[str, Purpose, str, Rule, tuple[str, ...]], ...] = (
                (
                    "Service charges",
                    Purpose.SERVICE,
                    G,
                    Fixed(method="fixed", amount=Decimal(2500)),
                    (),
                ),
                ("Water", Purpose.WATER, G, Shared(method="shared", total=Decimal(3400)), ()),
                (
                    "Sinking fund",
                    Purpose.SINKING_FUND,
                    SINKING,
                    Fixed(method="fixed", amount=Decimal(500)),
                    ("sinking_minimum",),
                ),
            )
            for position, (name, purpose, fund, rule, accepted) in enumerate(charges, 1):
                head = save_head(
                    uow,
                    self._clock,
                    HeadDetails(
                        name=name,
                        purpose=purpose,
                        fund_id=funds[fund],
                        income_account_id=income if fund == G else None,
                        bears_interest=True,
                        counts_for_gst=fund == G,
                        position=position,
                        active=True,
                    ),
                )
                add_charge_policy(
                    uow,
                    self._clock,
                    head.id,
                    ChargePolicyDetails(OPENS, None, Per.MONTH, rule, AppliesTo(), MEETING),
                    accepted,
                )

    def _prepare(self, month: date, bill_date: date) -> uuid.UUID:
        with self._example.as_("accountant") as uow:
            details = RunDetails("regular", month, None, bill_date, None, (), (), None)
            run = prepare_run(uow, self._clock, details)
            submit_run(uow, self._clock, run.id)
            return run.id

    def _issue(self, month: date) -> None:
        run_id = self._prepare(month, month)
        with self._example.as_("treasurer") as uow:
            approve_run(uow, self._clock, run_id)
        # What the worker does. Its own event finds nothing left to do later.
        issuer = BillIssuer(self._clock)
        while True:
            with self._example.as_("treasurer") as uow:
                issuer.handle(
                    uow,
                    Received(uuid.uuid7(), BillBatchDue(run_id=run_id), self._clock.now()),
                )
                run = uow.session.get_one(BillRun, run_id)
                if run.problem is not None:
                    raise RuntimeError(run.problem)
                if run.status == "issued":
                    return

    def _payments(self, month: date, *, latest: bool) -> None:
        """Most pay by bank within some days, one pays cash, one is late, and one cheque
        comes back."""
        number = f"{month:%y%m}"
        for flat, days in (("A-202", 4), ("B-101", 6), ("B-202", 8)):
            self._pay(flat, month, days, "bank_transfer", f"UTR{number}{flat[0]}{flat[2:]}77")
        # The owner who signs in to the app still owes a part of the latest bill.
        self._pay("A-101", month, 9, "cash", None, part=Decimal(2000) if latest else None)
        cheque = self._pay("A-102", month, 10, "cheque", f"{number}21")
        if latest:
            return
        with self._example.as_("treasurer") as uow:
            if cheque:
                clear_cheque(
                    uow, self._clock, cheque, month + timedelta(days=12), self._account(uow, BANK)
                )
        returned = self._pay("B-102", month, 11, "cheque", f"{number}88", part=Decimal(5000))
        if returned:
            with self._example.as_("treasurer") as uow:
                bounce = Bounce(
                    month + timedelta(days=14), "The account did not have enough money", True
                )
                bounce_cheque(uow, self._clock, returned, bounce)

    def _pay(
        self,
        flat: str,
        month: date,
        days: int,
        method: str,
        reference: str | None,
        part: Decimal | None = None,
    ) -> uuid.UUID | None:
        day = month + timedelta(days=days)
        if day > self._today:
            return None
        with self._example.as_("accountant") as uow:
            account = next(one.account.id for one in list_accounts(uow).items if one.flat == flat)
            amount = part or read_account(uow, account).shown.owed
            if not amount:
                return None
            money = {"cash": CASH, "bank_transfer": BANK}.get(method)
            return record_payment(
                uow,
                self._clock,
                NewPayment(
                    method,
                    amount,
                    day,
                    (Share(amount, account),),
                    reference=reference,
                    bank_name="Another Invented Bank" if method == "cheque" else None,
                    cheque_date=day if method == "cheque" else None,
                    money_account_id=self._account(uow, money) if money else None,
                ),
            ).id

    def _work_to_do(self, next_month: date) -> None:
        """Money that nobody recognised, a correction and the next bills wait for somebody."""
        with self._example.as_("accountant") as uow:
            record_payment(
                uow,
                self._clock,
                NewPayment(
                    "bank_transfer",
                    Decimal(3425),
                    self._today,
                    (),
                    payer="L M MEHTA",
                    reference="UTR99120045",
                    money_account_id=self._account(uow, BANK),
                ),
            )
            late = next(one.account.id for one in list_accounts(uow).items if one.flat == "A-201")
            found = [
                (item, due)
                for item, dues in read_account(uow, late).items
                for due in dues
                if due.component.kind == "interest" and item.source_type == "invoice"
            ]
            if found:
                item, due = found[-1]
                prepare_adjustment(
                    uow,
                    self._clock,
                    AdjustmentDetails(
                        kind="credit_note",
                        account_id=late,
                        on=self._today,
                        reason="The owner was in hospital. The committee agreed to waive it",
                        item_id=item.id,
                        cause="waiver",
                        amounts={due.component.id: due.unpaid},
                    ),
                )
        self._prepare(next_month, self._today)

    @staticmethod
    def _account(uow: SocietyUnitOfWork, code: str) -> uuid.UUID:
        return next(one.id for one in Books(uow).accounts.values() if one.code == code)
