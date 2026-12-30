"""Cash, cheques and bank transfers, and what they settle. Rows of the posting matrix are named."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from typing import Any

import pytest

from tests.billing import Billing, set_up
from tests.town import WHY, Town, refused

SPAN = "start=2026-04-01&end=2027-03-31"


@pytest.fixture
def billing(town: Town) -> Billing:
    """April is billed: 3,500 for every flat, due on the 10th."""
    found = set_up(town, bounce_charge="200")
    found.issue("2026-04-01")
    return found


def body(billing: Billing, method: str, on: str, *shares: tuple[str, str], **more: Any) -> Any:
    amount = sum((Decimal(one) for _, one in shares), Decimal(0))
    values = {
        "method": method,
        "amount": str(amount),
        "received_on": on,
        "shares": [{"unit_id": billing.units[flat], "amount": one} for flat, one in shares],
    }
    if method == "cheque":
        values |= {"reference": "000123", "bank_name": "Example Bank", "cheque_date": on}
    else:
        code = "1010" if method == "cash" else "1020"
        values["money_account_id"] = billing.books.account(code)
    if method == "bank_transfer":
        values["reference"] = "UTR 0001"
    return {**values, **more}


def pay(billing: Billing, method: str, on: str, *shares: tuple[str, str], **more: Any) -> Any:
    return billing.do("accountant", "/payments", body(billing, method, on, *shares, **more))


def clear(billing: Billing, payment: Any, on: str) -> Any:
    bank = {"on": on, "bank_account_id": billing.books.account("1020")}
    return billing.do("treasurer", f"/payments/{payment['id']}/clear", bank)


def bounce(billing: Billing, payment: Any, on: str, **more: Any) -> Any:
    why = {"on": on, "reason": "funds insufficient", **more}
    return billing.do("treasurer", f"/payments/{payment['id']}/bounce", why)


def owed(billing: Billing, flat: str) -> tuple[str, str]:
    account = billing.account(flat)
    return account["owed"], account["advance"]


def balances(billing: Billing, *codes: str) -> list[Decimal]:
    return [billing.books.balance(code) for code in codes]


# Receiving


def test_a_part_payment_leaves_the_rest_due(billing: Billing) -> None:
    payment = pay(billing, "cash", "2026-04-20", ("A-101", "1500"))
    (receipt,) = payment["receipts"]
    assert (receipt["number"], receipt["flat"], receipt["advance"]) == (
        "RC/2026-27/00001", "A-101", "0.00",
    )  # fmt: skip
    assert (payment["status"], owed(billing, "A-101")) == ("received", ("2000.00", "0.00"))
    billing.issue("2026-05-01")
    # 3,500 for ten days, and what is left for eleven.
    interest = billing.invoice("A-101", "2026-05-01")["interest"]
    assert sum(Decimal(one["principal"]) for one in interest if one["days"] == 11) == 2000
    assert {one["until"] for one in interest} == {"2026-04-19", "2026-04-30"}
    billing.sound()


def test_too_much_becomes_an_advance_that_the_next_bill_uses(billing: Billing) -> None:
    payment = pay(billing, "bank_transfer", "2026-04-09", ("A-101", "8000"))
    assert payment["receipts"][0]["advance"] == "4500.00"
    assert owed(billing, "A-101") == ("0.00", "4500.00")
    billing.issue("2026-05-01")
    assert owed(billing, "A-101") == ("0.00", "1000.00")
    assert billing.invoice("A-101", "2026-05-01")["state"] == "paid"
    billing.sound()


def test_one_cheque_for_three_flats_gives_three_receipts(billing: Billing) -> None:
    """Rows "Cheque received" and "Cheque cleared"."""
    flats = ("A-101", "3500"), ("A-102", "3500"), ("B-101", "4000")
    payment = pay(billing, "cheque", "2026-04-08", *flats)
    assert [(one["flat"], one["amount"]) for one in payment["receipts"]] == [
        ("A-101", "3500.00"), ("A-102", "3500.00"), ("B-101", "4000.00"),
    ]  # fmt: skip
    assert len({one["number"] for one in payment["receipts"]}) == 3
    assert balances(billing, "1030", "1020", "1110", "2010") == [11000, 0, 17500, -500]
    # Whoever took it cannot confirm that the bank has the money.
    path = f"/payments/{payment['id']}/clear"
    bank = {"on": "2026-04-10", "bank_account_id": billing.books.account("1020")}
    refused(billing.send("accountant", path, bank), 403, "accounting.second_person_needed")
    cash = {**bank, "bank_account_id": billing.books.account("1010")}
    refused(billing.send("treasurer", path, cash), 422, "request.invalid")
    assert clear(billing, payment, "2026-04-10")["status"] == "cleared"
    refused(billing.send("treasurer", path, bank), 409, "payments.not_in_this_state")
    assert balances(billing, "1030", "1020") == [0, 11000]
    billing.sound()


@pytest.mark.parametrize("cleared", [False, True])
def test_a_returned_cheque_opens_the_dues_again(billing: Billing, *, cleared: bool) -> None:
    """Rows "Cheque bounced" before and after clearing, and "Bounce charge"."""
    payment = pay(billing, "cheque", "2026-04-08", ("A-101", "3500"), ("A-102", "4000"))
    if cleared:
        clear(billing, payment, "2026-04-10")
    after = bounce(billing, payment, "2026-04-15")
    assert (after["status"], after["bounce_reason"]) == ("bounced", "funds insufficient")
    # The charge is for the cheque, and so only once.
    assert [owed(billing, one) for one in ("A-101", "A-102")] == [
        ("3700.00", "0.00"), ("3500.00", "0.00"),
    ]  # fmt: skip
    assert balances(billing, "1030", "1020", "2010", "4130") == [0, 0, 0, -200]
    billing.issue("2026-05-01")
    # Interest as if it had never come.
    assert billing.invoice("A-101", "2026-05-01")["interest"][0]["since"] == "2026-04-11"
    billing.sound()


def test_a_returned_cheque_whose_advance_was_used(billing: Billing) -> None:
    """Row "Bounced, and the advance was already applied"."""
    payment = pay(billing, "cheque", "2026-04-08", ("A-101", "5000"))
    billing.issue("2026-05-01")
    assert owed(billing, "A-101") == ("2000.00", "0.00")
    bounce(billing, payment, "2026-05-02", charge=False)
    assert owed(billing, "A-101") == ("7000.00", "0.00")
    billing.sound()


def test_a_transfer_that_is_entered_late_corrects_the_interest(billing: Billing) -> None:
    billing.issue("2026-05-01")
    assert owed(billing, "A-101")[0] == "7023.01"
    billing.books.close(1)
    late = {"paid_on": "2026-04-10"}
    payment = pay(billing, "bank_transfer", "2026-05-02", ("A-101", "3500"), **late)
    # April is closed, so the entry is on the first day that is open.
    assert (payment["paid_on"], payment["entered_on"]) == ("2026-04-10", "2026-05-01")
    account = billing.account("A-101")
    assert account["owed"] == "3500.00"
    rows = billing.read(f"/receivable-accounts/{account['id']}/statement?{SPAN}")["rows"]
    assert [(row["kind"], row["amount"]) for row in rows] == [
        ("invoice", "3500.00"),
        ("invoice", "3523.01"),
        ("receipt", "-3500.00"),
        ("credit_note", "-23.01"),
    ]
    billing.sound()


def test_money_that_nobody_recognises_is_matched_later(billing: Billing) -> None:
    """Rows "Unidentified money received" and "matched"."""
    payment = pay(billing, "bank_transfer", "2026-04-09", amount="4000")
    assert (payment["status"], payment["receipts"]) == ("unidentified", [])
    assert balances(billing, "1020", "2060") == [4000, -4000]
    waiting = billing.read("/payments-waiting")
    assert (waiting["unidentified"], waiting["unidentified_total"]) == (1, "4000.00")
    billing.issue("2026-05-01")
    path = f"/payments/{payment['id']}/match"
    unit = billing.units["A-101"]
    wrong = {"shares": [{"unit_id": unit, "amount": "3000"}]}
    refused(billing.send("accountant", path, wrong), 422, "request.invalid")
    matched = billing.do("accountant", path, {"shares": [{"unit_id": unit, "amount": "4000"}]})
    assert (matched["status"], matched["receipts"][0]["flat"]) == ("received", "A-101")
    assert balances(billing, "1020", "2060") == [4000, 0]
    # It was paid in time, so there is no interest: 7,000 less 4,000.
    assert owed(billing, "A-101") == ("3000.00", "0.00")
    billing.sound()


# Mistakes


def test_a_mistake_is_cancelled_by_two_people(billing: Billing) -> None:
    payment = pay(billing, "cash", "2026-04-08", ("A-101", "3500"))
    path = f"/payments/{payment['id']}"
    refused(billing.send("treasurer", f"{path}/cancel"), 409, "payments.not_in_this_state")
    asked = billing.do("accountant", f"{path}/request-cancel", WHY)
    assert (asked["status"], asked["cancel_asked"]) == ("received", True)
    assert [one["id"] for one in billing.read("/payments?show=to_cancel")["items"]] == [
        payment["id"]
    ]
    refused(billing.send("accountant", f"{path}/cancel"), 403, "access.denied")
    assert not billing.do("treasurer", f"{path}/refuse-cancel", WHY)["cancel_asked"]
    billing.do("accountant", f"{path}/request-cancel", WHY)
    after = billing.do("treasurer", f"{path}/cancel")
    assert (after["status"], after["cancel_asked"]) == ("cancelled", False)
    assert owed(billing, "A-101") == ("3500.00", "0.00")
    assert balances(billing, "1010") == [0]
    # The number is not used again.
    again = pay(billing, "cash", "2026-04-08", ("A-102", "3500"))
    assert again["receipts"][0]["number"] == "RC/2026-27/00002"
    billing.sound()


def test_money_that_was_never_ours_is_cancelled_too(billing: Billing) -> None:
    payment = pay(billing, "bank_transfer", "2026-04-09", amount="4000")
    billing.do("accountant", f"/payments/{payment['id']}/request-cancel", WHY)
    billing.do("treasurer", f"/payments/{payment['id']}/cancel")
    assert balances(billing, "1020", "2060") == [0, 0]


def test_the_same_number_is_asked_about(billing: Billing) -> None:
    first = pay(billing, "cheque", "2026-04-08", ("A-101", "3500"))
    again = body(billing, "cheque", "2026-04-09", ("A-102", "3500"), reference="0001 23")
    refused(billing.send("accountant", "/payments", again), 409, "payments.looks_recorded")
    billing.do("accountant", "/payments", {**again, "not_the_same": True})
    # After it was returned, the same cheque is often paid in once more.
    other = body(billing, "cheque", "2026-04-09", ("A-102", "10"), reference="777")
    returned = billing.do("accountant", "/payments", other)
    bounce(billing, returned, "2026-04-10")
    billing.do("accountant", "/payments", other)
    assert first["reference"] == "000123"


def test_a_repeated_request_records_once(billing: Billing) -> None:
    new = body(billing, "cash", "2026-04-08", ("A-101", "3500"))
    one, two = (billing.send("accountant", "/payments", new, key="same-key-1") for _ in range(2))
    assert one.json() == two.json()
    assert len(billing.read("/payments")["items"]) == 1


@pytest.mark.parametrize(
    ("method", "change", "field", "code"),
    [
        ("cash", {"received_on": "2027-02-01"}, "received_on", "in_future"),
        ("cash", {"amount": "3400"}, "shares", "does_not_add_up"),
        ("cash", {"shares": []}, "shares", "payer_needed"),
        ("cash", {"money_account_id": None}, "money_account_id", "wrong_account"),
        ("cash", {"cheque_date": "2026-04-08"}, "cheque_date", "only_cheques"),
        ("cheque", {"reference": " - "}, "reference", "reference_needed"),
        ("cheque", {"cheque_date": "2026-04-09"}, "cheque_date", "post_dated"),
        ("cheque", {"cheque_date": "2026-01-07"}, "cheque_date", "too_old"),
        ("cheque", {"cheque_date": None}, "cheque_date", "date_needed"),
        ("bank_transfer", {"paid_on": "2026-04-09"}, "paid_on", "after_received"),
    ],
)
def test_what_is_refused(billing: Billing, method: str, change: Any, field: str, code: str) -> None:
    new = {**body(billing, method, "2026-04-08", ("A-101", "3500")), **change}
    problem = refused(billing.send("accountant", "/payments", new), 422, "request.invalid")
    assert (f"body.{field}", code) in {(one["field"], one["code"]) for one in problem["errors"]}


def test_a_member_is_named_once(billing: Billing) -> None:
    twice = body(billing, "cash", "2026-04-08", ("A-101", "1"), ("A-101", "1"))
    refused(billing.send("accountant", "/payments", twice), 422, "request.invalid")
    both = body(billing, "cash", "2026-04-08", ("A-101", "1"))
    both["shares"][0]["account_id"] = billing.account("A-101")["id"]
    refused(billing.send("accountant", "/payments", both), 422, "request.invalid")


# Owners


def test_a_new_co_owner_changes_nothing(billing: Billing) -> None:
    before = billing.account("A-101")
    billing.own("A-101", "2026-04-15", "Farah Khan", "Imran Khan")
    pay(billing, "cash", "2026-04-20", ("A-101", "500"))
    after = billing.account("A-101")
    assert (after["id"], after["owed"]) == (before["id"], "3000.00")


def test_dues_on_any_past_day(billing: Billing) -> None:
    pay(billing, "cash", "2026-04-20", ("A-101", "1500"))
    pay(billing, "cash", "2026-05-05", ("A-101", "1000"))

    def on(day: str) -> Decimal:
        ageing = billing.read(f"/dues-ageing?as_of={day}")
        return next(Decimal(one["total"]) for one in ageing["rows"] if one["flat"] == "A-101")

    assert [on(f"2026-{day}") for day in ("04-19", "04-20", "05-04", "05-05")] == [
        3500, 2000, 2000, 1000,
    ]  # fmt: skip


def test_people_see_their_own_receipts(billing: Billing) -> None:
    mine = pay(billing, "cheque", "2026-04-08", ("A-101", "3500"), ("A-102", "3500"))
    farah = billing.with_login("Farah Khan", "9000000005")
    (shown,) = billing.read("/my-receipts", farah)["items"]
    assert (shown["flat"], shown["amount"], shown["payment_total"], shown["status"]) == (
        "A-101", "3500.00", "7000.00", "in_hand",
    )  # fmt: skip
    assert billing.read(f"/my-receipts/{shown['id']}", farah) == shown
    other = next(one["id"] for one in mine["receipts"] if one["flat"] == "A-102")
    path = f"/my-receipts/{other}"
    refused(farah.inside(billing.society, "GET", path), 404, "resource.not_found")
    refused(farah.inside(billing.society, "GET", f"/receipts/{other}"), 403, "access.denied")
    assert billing.read(f"/receipts/{other}")["number"]


def test_lists(billing: Billing) -> None:
    pay(billing, "cash", "2026-04-08", ("A-101", "3500"), payer="Uncle of Farah")
    pay(billing, "cheque", "2026-04-08", ("A-102", "3500"))

    def found(query: str) -> list[str]:
        return [one["method"] for one in billing.read(f"/payments?{query}")["items"]]

    assert found("show=all") == ["cheque", "cash"]
    assert (found("show=in_hand"), found("search=uncle"), found("search=a-102")) == (
        ["cheque"], ["cash"], ["cheque"],
    )  # fmt: skip
    account = billing.account("A-101")["id"]
    assert found(f"account_id={account}") == ["cash"]
    page = billing.read("/payments?limit=1")
    assert billing.read(f"/payments?cursor={page['next_cursor']}")["items"][0]["method"] == "cash"


def test_two_payments_at_the_same_moment(billing: Billing) -> None:
    """Both find the same due unpaid, and only one of them may settle it."""

    def one(number: int) -> int:
        new = body(billing, "cash", "2026-04-08", ("A-101", "3500"), payer=f"Person {number}")
        return billing.send("accountant", "/payments", new).status_code

    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(one, range(4))) == [201] * 4
    assert owed(billing, "A-101") == ("0.00", "10500.00")
    billing.sound()
