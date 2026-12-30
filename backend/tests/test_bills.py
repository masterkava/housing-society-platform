"""Bills, interest and corrections, through the API and the worker."""

from decimal import Decimal
from typing import Any

import pytest

from app.modules.accounting.public import PeriodNotOpen
from app.modules.billing.application import documents, runs
from tests.billing import DECIDED, POLICY, SERVICE, Billing, set_up
from tests.town import WHY, Town, refused


@pytest.fixture
def billing(town: Town) -> Billing:
    return set_up(town)


def test_a_month_is_billed_and_posted(billing: Billing) -> None:
    run = billing.issue("2026-04-01")
    assert (run["issued"], run["issued_total"], run["problems"]) == (8, "28000.00", 0)
    invoice = billing.invoice("A-101", "2026-04-01")
    assert (invoice["number"], invoice["due_on"], invoice["state"]) == (
        "BL/2026-27/00001", "2026-04-10", "unpaid",
    )  # fmt: skip
    assert [(line["name"], line["amount"]) for line in invoice["lines"]] == [
        ("Service charges", "3000.00"),
        ("Water", "300.00"),
        ("Sinking fund", "200.00"),
    ]
    books = billing.books
    assert [books.balance(code) for code in ("1110", "4010", "4020", "3030")] == [
        28000, -24000, -2400, -1600,
    ]  # fmt: skip
    billing.sound()


def test_interest_is_charged_on_the_next_bill_and_never_twice(billing: Billing) -> None:
    billing.issue("2026-04-01")
    billing.issue("2026-05-01")
    may = billing.invoice("A-101", "2026-05-01")
    # 11 to 30 April are 20 days: 3,500 x 12% x 20 / 365.
    assert may["lines"][-1]["amount"] == "23.01"
    assert [(one["since"], one["until"], one["days"]) for one in may["interest"]] == [
        ("2026-04-11", "2026-04-30", 20)
    ] * 3
    billing.issue("2026-06-01")
    june = billing.invoice("A-101", "2026-06-01")
    # April for 31 days, and May for 21. Nothing on the interest itself.
    expected = Decimal("3500") * 12 / 100 / 365
    assert Decimal(june["lines"][-1]["amount"]) == sum(
        (expected * days).quantize(Decimal("0.01")) for days in (31, 21)
    )
    assert june["brought_forward"] == "7023.01"
    assert Decimal(june["payable"]) == Decimal(june["total"]) + Decimal("7023.01")
    billing.sound()


# Runs


def test_nobody_approves_their_own_bills_and_only_one_run_is_open(billing: Billing) -> None:
    may = {"starts_on": "2026-05-01", "bill_date": "2026-05-01"}
    run = billing.draft("2026-04-01")
    refused(
        billing.send("accountant", "/bill-runs", may),
        409, "billing.another_run_open",
    )  # fmt: skip
    refused(
        billing.send("treasurer", f"/bill-runs/{run['id']}/approve"), 409, "billing.run_not_open"
    )
    billing.do("accountant", f"/bill-runs/{run['id']}/submit")
    refused(billing.send("accountant", f"/bill-runs/{run['id']}/approve"), 403, "access.denied")
    back = billing.do("treasurer", f"/bill-runs/{run['id']}/reject", WHY)
    assert (back["status"], back["decision_reason"]) == ("draft", WHY["reason"])
    billing.do("accountant", f"/bill-runs/{run['id']}/withdraw")
    assert billing.read("/bill-runs")["items"] == []


def test_no_flat_is_billed_twice_for_a_month(billing: Billing) -> None:
    left_out = [billing.units["A-101"]]
    first = billing.issue("2026-04-01", left_out=left_out)
    assert first["issued"] == 7
    again = billing.draft("2026-04-01")
    # Only the one that was left out.
    assert [item["flat"] for item in again["items"]] == ["A-101"]
    changed = billing.do(
        "accountant",
        f"/bill-runs/{again['id']}",
        {"version": again["version"], "bill_date": "2026-04-01", "left_out": left_out},
        "PUT",
    )
    refused(
        billing.send("accountant", f"/bill-runs/{again['id']}/submit"),
        409,
        "billing.nothing_to_bill",
    )
    body = {"version": changed["version"], "bill_date": "2026-04-01"}
    billing.do("accountant", f"/bill-runs/{again['id']}", body, "PUT")
    billing.do("accountant", f"/bill-runs/{again['id']}/submit")
    billing.do("treasurer", f"/bill-runs/{again['id']}/approve")
    billing.work()
    assert billing.books.balance("1110") == 28000
    billing.sound()


def test_what_is_missing_stops_a_run_until_it_is_left_out(billing: Billing) -> None:
    billing.head("Repair fund", {"method": "area", "rate": "2", "measure": "carpet"})
    run = billing.draft("2026-04-01")
    assert run["problems"] == 8
    assert run["items"][0]["problems"] == [{"code": "no_measurement", "charge": "Repair fund"}]
    refused(
        billing.send("accountant", f"/bill-runs/{run['id']}/submit"),
        409,
        "billing.run_has_problems",
    )
    for flat, unit in billing.units.items():
        if flat != "B-202":
            size = {
                "kind": "carpet",
                "value": "650.5",
                "source": "deed",
                "valid_from": "2020-01-01",
            }
            billing.office("POST", f"/units/{unit}/measurements", size)
    body: dict[str, Any] = {
        "version": run["version"],
        "bill_date": "2026-04-01",
        "left_out": [billing.units["B-202"]],
    }
    run = billing.do("accountant", f"/bill-runs/{run['id']}", body, "PUT")
    assert (run["problems"], run["bills"], run["charges"]) == (0, 7, "33607.00")
    assert run["items"][-1]["left_out"] is True
    billing.do("accountant", f"/bill-runs/{run['id']}/submit")


def test_an_interrupted_run_goes_on_where_it_stopped(
    billing: Billing, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runs, "BATCH", 3)
    issue, calls = documents.issue_bill, []

    def fails_once(*args: Any) -> Any:
        calls.append(1)
        if len(calls) == 5:
            raise PeriodNotOpen
        return issue(*args)

    monkeypatch.setattr(runs, "issue_bill", fails_once)
    run = billing.draft("2026-04-01")
    billing.do("accountant", f"/bill-runs/{run['id']}/submit")
    billing.do("treasurer", f"/bill-runs/{run['id']}/approve")
    billing.work()
    stopped = billing.read(f"/bill-runs/{run['id']}")
    assert (stopped["status"], stopped["problem"], stopped["issued"]) == (
        "issuing", "accounting.period_not_open", 3,
    )  # fmt: skip
    # No month closes on half of the bills.
    assert billing.books.failing_checks() == ["bills_complete"]
    billing.do("treasurer", f"/bill-runs/{run['id']}/continue")
    billing.work()
    done = billing.read(f"/bill-runs/{run['id']}")
    assert (done["status"], done["issued"]) == ("issued", 8)
    numbers = [one["number"] for one in billing.read("/invoices")["items"]]
    assert sorted(numbers) == [f"BL/2026-27/{n:05}" for n in range(1, 9)]
    billing.sound()


def test_a_supplementary_bill_needs_a_reason_and_charges_no_interest(billing: Billing) -> None:
    billing.issue("2026-04-01")
    billing.head(
        "Painting", {"method": "fixed", "amount": "1000"}, starts_on="2026-05-01", per="bill"
    )
    body: dict[str, Any] = {
        "kind": "supplementary",
        "starts_on": "2026-05-01",
        "bill_date": "2026-05-15",
        "head_ids": [billing.heads["Painting"]],
    }
    refused(billing.send("accountant", "/bill-runs", body), 422, "request.invalid")
    run = billing.issue(**{**body, "reason": "special meeting"})
    assert (run["issued_total"], run["interest"]) == ("8000.00", "0.00")
    billing.sound()


# Interest


def test_a_correction_also_corrects_the_interest(billing: Billing) -> None:
    billing.issue("2026-04-01")
    billing.issue("2026-05-01")
    account = billing.account("A-101")
    april = account["open_items"][0]
    service = next(one for one in april["components"] if one["charge"] == "Service charges")
    # Half of April's service charge should never have been billed.
    billing.adjust(
        "credit_note", "A-101", "2026-05-20", item_id=april["id"], cause="correction",
        amounts=[{"component_id": service["id"], "amount": "1500"}],
    )  # fmt: skip
    after = billing.account("A-101")
    # 2,000 for 20 days is 13.15 and not 23.01.
    assert Decimal(after["owed"]) == 7000 - 1500 + Decimal("13.15")
    start_end = "start=2026-04-01&end=2026-06-30"
    statement = billing.read(f"/receivable-accounts/{account['id']}/statement?{start_end}")
    assert [(row["kind"], row["amount"]) for row in statement["rows"]] == [
        ("invoice", "3500.00"),
        ("invoice", "3523.01"),
        ("credit_note", "-1500.00"),
        ("credit_note", "-9.86"),
    ]
    assert statement["closing"] == after["owed"]
    billing.sound()


def test_a_waiver_counts_from_its_own_day(billing: Billing) -> None:
    billing.issue("2026-04-01")
    billing.issue("2026-05-01")
    april, may = billing.account("A-101")["open_items"]
    waived = [{"component_id": one["id"], "amount": one["unpaid"]} for one in april["components"]]
    billing.adjust(
        "credit_note", "A-101", "2026-05-21", item_id=april["id"], cause="waiver", amounts=waived
    )
    assert billing.account("A-101")["owed"] == "3523.01"
    billing.issue("2026-06-01")
    interest = billing.invoice("A-101", "2026-06-01")["interest"]
    # April's dues bear interest from 1 to 20 May, and May's from the 11th.
    assert {(one["reference"], one["since"], one["until"]) for one in interest} == {
        (april["reference"], "2026-05-01", "2026-05-20"),
        (may["reference"], "2026-05-11", "2026-05-31"),
    }
    billing.sound()


def test_nobody_pays_interest_on_a_charge_that_bears_none(billing: Billing) -> None:
    billing.head("Hall", {"method": "fixed", "amount": "500"}, bears_interest=False)
    billing.issue("2026-04-01")
    billing.issue("2026-05-01")
    assert billing.invoice("A-101", "2026-05-01")["lines"][-1]["amount"] == "23.01"


# Corrections


def test_a_cancelled_bill_is_replaced_by_one_that_names_it(billing: Billing) -> None:
    billing.issue("2026-04-01")
    billing.issue("2026-05-01")
    may = billing.invoice("A-101", "2026-05-01")
    item = billing.account("A-101")["open_items"][1]
    billing.adjust("credit_note", "A-101", "2026-05-02", item_id=item["id"], cause="cancellation")
    assert billing.invoice("A-101", "2026-05-01")["state"] == "cancelled"
    assert billing.account("A-101")["owed"] == "3500.00"
    run = billing.issue("2026-05-01")
    assert run["issued"] == 1
    new = billing.invoice("A-101", "2026-05-01")
    assert (new["kind"], new["replaces_id"], new["total"]) == (
        "replacement",
        may["id"],
        may["total"],
    )
    billing.sound()


def test_a_write_off_needs_three_people(billing: Billing) -> None:
    billing.issue("2026-04-01")
    item = billing.account("A-101")["open_items"][0]
    amounts = [{"component_id": one["id"], "amount": one["unpaid"]} for one in item["components"]]
    body = {
        "kind": "write_off", "account_id": billing.account("A-101")["id"], "on": "2026-05-01",
        "amounts": amounts, **WHY,
    }  # fmt: skip
    row = billing.do("accountant", "/adjustments", body)
    assert billing.read("/adjustments?show=waiting")["items"][0]["id"] == row["id"]
    refused(
        billing.send("chairman", f"/adjustments/{row['id']}/second"),
        409,
        "billing.adjustment_not_open",
    )
    billing.do("treasurer", f"/adjustments/{row['id']}/approve")
    assert billing.books.balance("5210") == 0
    billing.do("chairman", f"/adjustments/{row['id']}/second")
    # The sinking fund bears its own part.
    assert [billing.books.balance(code) for code in ("5210", "3030")] == [3300, -1400]
    assert billing.account("A-101")["owed"] == "0.00"
    assert billing.read("/adjustments?show=waiting")["items"] == []
    billing.sound()


def test_not_more_is_taken_off_than_was_charged(billing: Billing) -> None:
    billing.issue("2026-04-01")
    account = billing.account("A-101")
    item = account["open_items"][0]
    one = item["components"][0]
    body = {
        "kind": "credit_note", "account_id": account["id"], "on": "2026-05-01", "cause": "waiver",
        "item_id": item["id"], **WHY,
        "amounts": [{"component_id": one["id"], "amount": "3000.01"}],
    }  # fmt: skip
    refused(billing.send("accountant", "/adjustments", body), 422, "request.invalid")
    # Two requests that are each right, but not together.
    body["amounts"] = [{"component_id": one["id"], "amount": "2000"}]
    first, second = (billing.do("accountant", "/adjustments", body)["id"] for _ in range(2))
    billing.do("treasurer", f"/adjustments/{first}/approve")
    refused(billing.send("treasurer", f"/adjustments/{second}/approve"), 422, "request.invalid")
    billing.do("treasurer", f"/adjustments/{second}/reject", WHY)
    billing.sound()


def test_a_debit_note_adds_a_due(billing: Billing) -> None:
    billing.issue("2026-04-01")
    head = billing.heads["Service charges"]
    billing.adjust(
        "debit_note", "A-101", "2026-04-15", head_id=head, amount="250", due_on="2026-04-30"
    )
    item = billing.account("A-101")["open_items"][1]
    assert (item["source"], item["reference"], item["unpaid"]) == (
        "debit_note", "DN/2026-27/00001", "250.00",
    )  # fmt: skip
    billing.sound()


# Sales


def test_the_account_stays_while_one_owner_stays(billing: Billing) -> None:
    billing.issue("2026-04-01")
    before = billing.account("A-101")["id"]
    billing.own("A-101", "2026-04-20", "Farah Khan", "Zubin Khan")
    billing.issue("2026-05-01")
    billing.own("A-101", "2026-05-20", "Zubin Khan")
    billing.issue("2026-06-01")
    after = billing.account("A-101")
    assert (after["id"], after["party_name"], len(after["open_items"])) == (before, "Zubin Khan", 3)


def test_a_buyer_starts_with_nothing_and_can_take_over_the_dues(billing: Billing) -> None:
    billing.issue("2026-04-01")
    seller = billing.account("A-101")
    billing.own("A-101", "2026-04-20", "Wasim Akhtar")
    billing.issue("2026-05-01")
    buyer = billing.account("A-101")
    assert (buyer["party_name"], buyer["owed"]) == ("Wasim Akhtar", "3500.00")
    old = billing.read(f"/receivable-accounts/{seller['id']}")
    assert (old["closed_to_bills_on"], old["owed"]) == ("2026-04-20", "3500.00")
    body = {
        "kind": "transfer", "account_id": seller["id"], "on": "2026-05-10", **WHY,
        "item_ids": [old["open_items"][0]["id"]],
    }  # fmt: skip
    row = billing.do("accountant", "/adjustments", body)
    billing.do("treasurer", f"/adjustments/{row['id']}/approve")
    billing.do("chairman", f"/adjustments/{row['id']}/second")
    after = billing.read(f"/receivable-accounts/{seller['id']}")
    assert (after["owed"], after["open_items"]) == ("0.00", [])
    # What is settled can still be corrected.
    assert billing.read(f"/receivable-accounts/{seller['id']}?also_paid=true")["open_items"]
    buyer = billing.account("A-101")
    moved = buyer["open_items"][0]
    assert (buyer["owed"], moved["source"], moved["due_on"]) == (
        "7000.00",
        "transfer",
        "2026-04-10",
    )
    billing.issue("2026-06-01")
    # Nobody was charged for April before, so the interest goes on from the first late day.
    interest = billing.invoice("A-101", "2026-06-01")["interest"]
    assert min(one["since"] for one in interest) == "2026-04-11"
    billing.sound()


def test_people_see_only_their_own_dues(billing: Billing) -> None:
    billing.issue("2026-04-01")
    farah = billing.with_login("Farah Khan", "9000000005")
    (mine,) = billing.read("/my-dues", farah)["items"]
    assert (mine["flat"], mine["owed"], mine["dues"][0]["unpaid"]) == (
        "A-101",
        "3500.00",
        "3500.00",
    )
    billing.read(f"/my-invoices/{mine['invoices'][0]['id']}", farah)
    span = "start=2026-04-01&end=2026-04-30"
    assert billing.read(f"/my-dues/{mine['id']}/statement?{span}", farah)["closing"] == "3500.00"
    other = billing.account("A-102")["id"]
    refused(
        farah.inside(billing.society, "GET", f"/my-dues/{other}/statement?{span}"),
        404, "resource.not_found",
    )  # fmt: skip
    theirs = billing.invoice("A-102", "2026-04-01")["id"]
    refused(
        farah.inside(billing.society, "GET", f"/my-invoices/{theirs}"), 404, "resource.not_found"
    )
    refused(farah.inside(billing.society, "GET", f"/invoices/{theirs}"), 403, "access.denied")


# Settings


def test_state_rules_warn_or_refuse(billing: Billing) -> None:
    body = {**POLICY, "starts_on": "2026-05-01", "interest_percent": "12.5"}
    refused(billing.send("accountant", "/billing-policies", body), 422, "request.invalid")
    head = billing.heads["Service charges"]
    price = {
        "starts_on": "2026-05-01", "per": "month", **DECIDED,
        "rule": {"method": "area", "rate": "4", "measure": "carpet"},
    }  # fmt: skip
    general, income = billing.books.fund("General"), billing.books.account("4010")
    change = {
        "version": 1, "name": "Service charges", "purpose": "service", "fund_id": general,
        "income_account_id": income,
    }  # fmt: skip
    billing.do("accountant", f"/charge-heads/{head}", change, "PUT")
    warned = billing.send("accountant", f"/charge-heads/{head}/prices", price)
    refused(warned, 409, "billing.departs_from_state_rules")
    assert warned.json()["errors"][0]["code"] == "service_equal"
    shown = billing.do("accountant", f"/charge-heads/{head}/preview", {**price, "months": 3})
    assert (shown["departures"], shown["lines"][0]["problem"]) == (
        ["service_equal"],
        "no_measurement",
    )
    done = billing.do(
        "accountant", f"/charge-heads/{head}/prices", {**price, "accepted": ["service_equal"]}
    )
    assert done["prices"][0]["accepted"] == ["service_equal"]


def test_a_price_never_changes_for_a_month_that_is_billed(billing: Billing) -> None:
    billing.issue("2026-04-01")
    price = {"starts_on": "2026-04-15", "per": "month", "rule": SERVICE, **DECIDED}
    path = f"/charge-heads/{billing.heads['Service charges']}/prices"
    refused(billing.send("accountant", path, price), 422, "request.invalid")
    refused(billing.send("accountant", "/billing-policies", POLICY), 422, "request.invalid")
    billing.price("Service charges", {"method": "fixed", "amount": "3100"}, starts_on="2026-05-01")
    billing.issue("2026-05-01")
    assert billing.invoice("A-102", "2026-05-01")["lines"][0]["amount"] == "3100.00"
    assert billing.invoice("A-102", "2026-04-01")["lines"][0]["amount"] == "3000.00"


def test_water_by_meter(billing: Billing) -> None:
    bands = [{"up_to": "10", "rate": "5"}, {"rate": "8"}]
    rule = {"method": "quantity", "fixed": "50", "counted": "reading", "bands": bands}
    head = billing.head("Metered water", rule, income="4020")
    assert billing.draft("2026-04-01")["items"][0]["problems"][0]["code"] == "no_reading"
    readings = [{"unit_id": unit, "quantity": "12.5"} for unit in billing.units.values()]
    body = {"starts_on": "2026-04-01", "readings": readings}
    found = billing.do("accountant", f"/charge-heads/{head}/readings", body, "PUT")
    assert {one["quantity"] for one in found["items"]} == {"12.500"}
    run = billing.read("/bill-runs")["items"][0]
    body = {"version": run["version"], "bill_date": "2026-04-01"}
    run = billing.do("accountant", f"/bill-runs/{run['id']}", body, "PUT")
    # 50 + 10 x 5 + 2.5 x 8
    assert run["items"][0]["lines"][-1]["amount"] == "120.00"


def test_totals_are_rounded_to_the_rupee(town: Town) -> None:
    billing = set_up(town, months=1, round_to_rupee=True)
    billing.head("Parking", {"method": "fixed", "amount": "33.33"}, income="4030")
    billing.issue("2026-04-01")
    invoice = billing.invoice("A-101", "2026-04-01")
    assert (invoice["total"], invoice["lines"][-1]["amount"]) == ("3533.00", "-0.33")
    assert billing.books.balance("5220") == Decimal("2.64")
    billing.sound()
    item = billing.account("A-101")["open_items"][0]
    billing.adjust("credit_note", "A-101", "2026-04-02", item_id=item["id"], cause="cancellation")
    assert billing.books.balance("5220") == Decimal("2.31")
    assert billing.account("A-101")["owed"] == "0.00"
    billing.sound()


# GST


@pytest.mark.parametrize(("method", "tax"), [("whole", "1440.00"), ("excess", "90.00")])
def test_gst_above_the_monthly_limit(town: Town, method: str, tax: str) -> None:
    """The two readings of the rule, with the figures of FINANCIAL_ARCHITECTURE.md section 7.4."""
    billing = set_up(town, months=3, gst_method=method)
    billing.head("Upkeep", {"method": "fixed", "amount": "4500"})
    billing.issue("2026-04-01")
    invoice = billing.invoice("A-101", "2026-04-01")
    assert (invoice["lines"][-1]["kind"], invoice["lines"][-1]["amount"]) == ("tax", tax)
    # Half of the charges are taken off, and with them half of the tax.
    item = billing.account("A-101")["open_items"][0]
    amounts = [
        {"component_id": one["id"], "amount": str(Decimal(one["amount"]) / 2)}
        for one in item["components"]
        if one["kind"] == "principal"
    ]
    row = billing.adjust(
        "credit_note",
        "A-101",
        "2026-04-20",
        item_id=item["id"],
        cause="correction",
        amounts=amounts,
    )
    assert Decimal(row["total"]) == 4000 + Decimal(tax) / 2
    billing.sound()


def test_a_second_bill_that_passes_the_limit_taxes_the_first(town: Town) -> None:
    billing = set_up(town, months=3, gst_method="whole")
    billing.issue("2026-04-01")
    assert len(billing.invoice("A-101", "2026-04-01")["lines"]) == 3
    head = billing.head("Painting", {"method": "fixed", "amount": "5000"}, per="bill")
    billing.issue(
        "2026-04-01",
        kind="supplementary",
        head_ids=[head],
        reason="painting",
        bill_date="2026-04-05",
    )
    items = billing.account("A-101")["open_items"]
    # 18% of 5,000 on the new bill, and of the 3,500 before it by debit note.
    assert sorted(item["unpaid"] for item in items) == ["3500.00", "5900.00", "630.00"]
    assert billing.books.balance("2110") == -8 * 1530
    billing.sound()


# Ageing


def test_how_old_dues_were_on_a_past_day(billing: Billing) -> None:
    billing.issue("2026-04-01")
    billing.issue("2026-05-01")
    ageing = billing.read("/dues-ageing?as_of=2026-04-30")
    assert (ageing["totals"], len(ageing["rows"])) == (
        ["0.00", "28000.00", "0.00", "0.00", "0.00"],
        8,
    )
    ageing = billing.read("/dues-ageing?as_of=2026-05-10")
    assert ageing["rows"][0]["amounts"] == ["3523.01", "3500.00", "0.00", "0.00", "0.00"]
