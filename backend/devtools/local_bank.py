"""An invented statement of the local society's bank for this month and the last one. Most of it
fits the books, and some of it waits for somebody. This runs after the books are written."""

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.modules.accounting.public import Books, MoneyItem, add_months, money_items
from app.modules.payments.application.bank_accounts import add_bank_account
from app.modules.payments.application.matching import (
    Together,
    list_lines,
    match_by_hand,
    names_of_payments,
)
from app.modules.payments.application.reconciling import submit_reconciliation
from app.modules.payments.application.statements import NewStatement, import_statement
from app.modules.payments.infrastructure.tables import IncomingPayment
from devtools.example_year import OPENS, ExampleBooks

BANK = "Invented Bank"
TITLES = ["Date", "Narration", "Chq./Ref.No.", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"]

type Row = tuple[date, str, str, Decimal]


class ExampleBank:
    def __init__(self, example: ExampleBooks, today: date) -> None:
        self._example = example
        self._clock = example.clock
        self._today = today

    def write(self) -> None:
        """The bank is some days behind, as it is when somebody downloads the file."""
        first = self._today.replace(day=1)
        start = max(add_months(first, -1), OPENS)
        until = self._today - timedelta(days=2)
        if until <= start:
            return
        with self._example.as_("accountant") as uow:
            ledger = next(one.id for one in Books(uow).accounts.values() if one.code == "1020")
            account = add_bank_account(uow, self._clock, ledger, BANK, "2333").id
            items = money_items(uow, ledger, until=until)
            names = names_of_payments(uow, {one.source_id for one in items})
            before = sum((one.amount for one in items if one.on < start), Decimal(0))
            rows = [
                self._row(one, " ".join(names.get(one.source_id, ())), until)
                for one in items
                if one.on >= start
            ]
            # One transfer of the society has not reached the bank.
            out = next((one for one in reversed(rows) if one[3] < 0), None)
            rows = [one for one in rows if one is not out]
            rows += self._only_at_the_bank(start, until)
            cheque = uow.session.scalars(
                select(IncomingPayment).where(IncomingPayment.status == "in_hand")
            ).first()
            if cheque and cheque.received_on < until:
                day = min(cheque.received_on + timedelta(days=3), until)
                rows.append((day, "CLG CHQ DEP ANOTHER INVENTED BANK", cheque.reference or "",
                             cheque.amount))  # fmt: skip
            grid = self._file(sorted(rows, key=lambda one: one[0]), before)
            new = NewStatement(grid, from_on=start, until_on=until)
            import_statement(uow, self._clock, account, new, "statement-example.csv")
            # Somebody has looked at last month already.
            shown = list_lines(uow, account, limit=200).items
            clear = [
                Together([one.line.id], [fit.item_id])
                for one in shown
                for fit in one.suggestions
                if fit.clear and fit.item_id and one.line.booked_on < first
            ]
            if clear:
                match_by_hand(uow, self._clock, account, clear)
            if start < first:
                submit_reconciliation(
                    uow, self._clock, account, first - timedelta(days=1),
                    "The charges of the bank are still to be entered",
                )  # fmt: skip

    @staticmethod
    def _row(item: MoneyItem, name: str, until: date) -> Row:
        """Banks shorten what people wrote, and some book a day later."""
        day = min(item.on + timedelta(days=item.amount % 2 == 0), until)
        way = "NEFT CR" if item.amount > 0 else "NEFT DR"
        text = f"{way}-INVB0000001-{(name or item.narration).upper()[:34]}"
        return day, text, item.reference or "", item.amount

    def _only_at_the_bank(self, start: date, until: date) -> list[Row]:
        """What nobody has entered in the books yet."""
        last_month = start + timedelta(days=27)
        return [
            (last_month, "CONSOLIDATED CHARGES INCL GST", "", Decimal("-118.00")),
            (until - timedelta(days=1), "UPI-000000412207-SUNDAY MARKET STALL", "000000412207",
             Decimal("1500.00")),
            (until, "SMS ALERT CHARGES INCL GST", "", Decimal("-17.70")),
        ]  # fmt: skip

    @staticmethod
    def _file(rows: list[Row], opening: Decimal) -> list[list[str]]:
        found = [["Invented Bank, Example Branch"], [], TITLES]
        balance = opening
        for day, text, number, amount in rows:
            balance += amount
            sides = ["", f"{amount:,.2f}"] if amount > 0 else [f"{-amount:,.2f}", ""]
            found.append([f"{day:%d/%m/%Y}", text, number, *sides, f"{balance:,.2f}"])
        return found
