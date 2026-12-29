"""A society that keeps books, and short ways to write in them. Everything goes through the API."""

import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from httpx2 import Response

from tests.town import BIMAL, CHITRA, DEVAN, WHY, Resident, Town, ok

# Account code, amount to debit (or below zero, to credit), and if needed the fund and the
# sub-ledger as (kind, id).
LineOf = tuple[str, int | str] | tuple[str, int | str, str] | tuple[str, int | str, str, Any]


@dataclass
class Bookkeeping:
    society: uuid.UUID
    accountant: Resident
    treasurer: Resident
    chairman: Resident
    accounts: dict[str, dict[str, Any]] = field(default_factory=dict)
    funds: dict[str, dict[str, Any]] = field(default_factory=dict)

    def read(self, path: str, who: Resident | None = None) -> Any:
        return ok((who or self.accountant).inside(self.society, "GET", path)).json()

    def learn(self) -> None:
        self.accounts = {one["code"]: one for one in self.read("/accounts")["items"]}
        self.funds = {one["name"]: one for one in self.read("/funds")["items"]}

    def account(self, code: str) -> str:
        return str(self.accounts[code]["id"])

    def fund(self, name: str) -> str:
        return str(self.funds[name]["id"])

    # Vouchers

    def line(self, code: str, amount: int | str, fund: str = "General", of: Any = None) -> Any:
        value = Decimal(amount)
        return {
            "account_id": self.account(code),
            "fund_id": self.fund(fund),
            "debit" if value > 0 else "credit": str(abs(value)),
            "sub_ledger_kind": of[0] if of else None,
            "sub_ledger_id": str(of[1]) if of else None,
        }

    def body(self, day: str, *lines: LineOf, **more: Any) -> dict[str, Any]:
        written = [self.line(*line) for line in lines]
        return {"entry_date": day, "narration": "Invented", "lines": written, **more}

    def prepare(self, day: str, *lines: LineOf, **more: Any) -> str:
        """Handed in, and waiting for the treasurer."""
        body = self.body(day, *lines, **more)
        voucher = ok(self.accountant.inside(self.society, "POST", "/vouchers", body)).json()
        ok(self.accountant.inside(self.society, "POST", f"/vouchers/{voucher['id']}/submit"))
        return str(voucher["id"])

    def approve(self, voucher: str, who: Resident | None = None) -> Response:
        return (who or self.treasurer).inside(self.society, "POST", f"/vouchers/{voucher}/post")

    def enter(self, day: str, *lines: LineOf, **more: Any) -> str:
        """The id of the posted entry."""
        return str(ok(self.approve(self.prepare(day, *lines, **more))).json()["entry_id"])

    # Periods

    def periods(self, year: int = 0) -> list[dict[str, Any]]:
        """Of the latest year, unless said otherwise."""
        return list(self.read("/financial-years")["items"][year]["periods"])

    def period(self, number: int, year: int = 0) -> str:
        return next(str(one["id"]) for one in self.periods(year) if one["number"] == number)

    def step(self, number: int, what: str, who: Resident | None = None, year: int = 0) -> Response:
        path = f"/accounting-periods/{self.period(number, year)}/{what}"
        body = WHY if what.startswith("request") else None
        return (who or self.accountant).inside(self.society, "POST", path, body)

    def open_months(self, *numbers: int, year: int = 0) -> None:
        for number in numbers:
            ok(self.step(number, "open", year=year))

    def decide(self, who: Resident, what: str = "approve") -> Response:
        """On the request that is open."""
        request = self.read("/financial-years")["requests"][0]
        return who.inside(self.society, "POST", f"/close-requests/{request['id']}/{what}", WHY)

    def close(self, *numbers: int, year: int = 0) -> None:
        for number in numbers:
            ok(self.step(number, "request-close", year=year))
            ok(self.decide(self.treasurer))

    # Statements

    def balance(self, code: str, as_of: str = "2027-03-31") -> Decimal:
        """Debit less credit in the trial balance."""
        rows = self.read(f"/reports/trial-balance?as_of={as_of}")["rows"]
        found = [
            Decimal(row["debit"]) - Decimal(row["credit"]) for row in rows if row["code"] == code
        ]
        return found[0] if found else Decimal(0)

    def failing_checks(self) -> list[str]:
        return [one["key"] for one in self.read("/ledger-check")["items"] if not one["ok"]]


def staff_of(town: Town, society: uuid.UUID) -> Bookkeeping:
    return Bookkeeping(
        society,
        town.person(BIMAL, society, "accountant"),
        town.person(CHITRA, society, "treasurer"),
        town.person(DEVAN, society, "chairman"),
    )


def keep_books(town: Town, since: str = "2026-04-01", months: int = 3) -> Bookkeeping:
    """Started, with the first months open."""
    books = staff_of(town, town.society())
    body = {"chart": "cooperative", "from_month": since}
    ok(books.accountant.inside(books.society, "POST", "/books", body))
    first = min(one["number"] for one in books.periods())
    books.open_months(*range(first, first + months))
    books.learn()
    return books
