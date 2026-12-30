"""Bills and receipts as PDF, and the messages about them."""

import json
import re
import uuid
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import typst
from hypothesis import given
from hypothesis import strategies as st

from app.core import paper as core_paper
from app.core.paper import Highlight, Letterhead, Note, Paper, Sum, Table, draw, file_name
from app.modules.billing.application import papers as bill_papers
from app.modules.billing.application.documents import INTEREST_NAME, ROUNDING_NAME, TAX_NAME
from app.modules.billing.application.papers import bill_paper, read_bill_paper
from app.modules.billing.application.statements import read_invoice
from app.modules.billing.domain import explaining
from app.modules.billing.domain.explaining import how_charged
from app.modules.payments.application import papers as receipt_papers
from app.modules.payments.application.papers import read_receipt_paper
from app.modules.payments.application.recording import METHODS, UNTIL_CLEARED
from app.shared.wording import (
    Catalogue,
    Language,
    day_name,
    figure,
    in_words,
    rupees,
    span_name,
)
from tests.billing import Billing, set_up
from tests.conftest import FakeAccess, context_for
from tests.test_payments import bounce, pay
from tests.town import Resident, Town, refused

HERE = Path(core_paper.__file__).parent
FARAH = "Farah Khan", "9000000005"


@pytest.fixture
def billing(town: Town) -> Billing:
    return set_up(town, payment_note="Pay to account 0001 #1\nor *at the office*")


# Words


@pytest.mark.parametrize(
    ("amount", "shown", "words"),
    [
        ("0", "₹0", "Rupees Zero Only"),
        ("999.50", "₹999.50", "Rupees Nine Hundred Ninety-Nine and Fifty Paise Only"),
        ("7061", "₹7,061", "Rupees Seven Thousand Sixty-One Only"),
        ("100000", "₹1,00,000", "Rupees One Lakh Only"),
        (
            "123456789.05",
            "₹12,34,56,789.05",
            "Rupees Twelve Crore Thirty-Four Lakh Fifty-Six Thousand Seven Hundred Eighty-Nine"
            " and Five Paise Only",
        ),
    ],
)
def test_amounts(amount: str, shown: str, words: str) -> None:
    assert (rupees(Decimal(amount)), in_words(Decimal(amount))) == (shown, words)


@given(st.decimals(min_value=-(10**12), max_value=10**12, places=2))
def test_no_figure_is_lost_by_grouping(amount: Decimal) -> None:
    assert Decimal(figure(amount).replace(",", "")) == amount


def test_dates() -> None:
    assert day_name(date(2026, 9, 5)) == "5 Sep 2026"
    assert span_name(date(2026, 10, 1), date(2026, 10, 31)) == "October 2026"
    assert span_name(date(2026, 10, 1), date(2026, 12, 31)) == "October to December 2026"
    assert span_name(date(2026, 12, 1), date(2027, 1, 31)) == "December 2026 to January 2027"


# The same cases as in packages/domain/test, so that a paper and a screen say the same.
@pytest.mark.parametrize(
    ("inputs", "text"),
    [
        ({"times": "1", "size": "850.00", "rate": "2.50", "measure": "carpet"},
         "850 sq ft at ₹2.50"),
        ({"times": "1", "size": "2", "rate": "100", "measure": "cars"}, "2 at ₹100"),
        ({"times": "1", "size": "10", "rate": "2.3456"}, "10 at ₹2.3456"),
        ({"times": "1", "total": "3400", "weight": "1", "of_all": "8"},
         "One of 8 equal parts of ₹3,400"),
        ({"times": "1", "total": "3400", "weight": "3/2", "of_all": "8"},
         "1.5 of 8 parts of ₹3,400"),
        ({"times": "1", "percent": "10.000", "of": "2500"}, "10% of ₹2,500"),
        ({"times": "3", "quantity": "12.000", "counted": "reading"}, "12 on the meter"),
        ({"times": "3", "amount": "2500.00"}, "₹2,500, times 3"),
        ({"times": "1", "amount": "2500.00", "size": None}, ""),
    ],
)  # fmt: skip
def test_a_charge_is_explained(inputs: dict[str, str | None], text: str) -> None:
    assert how_charged(inputs) == text


# The other languages


@pytest.mark.parametrize("module", [bill_papers, receipt_papers, explaining])
def test_every_text_has_its_values_in_every_language(module: Any) -> None:
    words: Catalogue = module.WORDS
    for text, others in words.items():
        for other in others:
            assert other
            assert set(re.findall(r"{\w+}", other)) == set(re.findall(r"{\w+}", text)), text
    # What the code says to `say` is in the catalogue, so no paper fails for want of a word.
    said = set(re.findall(r'say\(\s*"([^"]+)"', Path(module.__file__).read_text()))
    assert said <= words.keys()


def test_values_that_become_words_are_in_the_catalogue() -> None:
    names = {*bill_papers.NAMES.values(), INTEREST_NAME, TAX_NAME, ROUNDING_NAME}
    assert names <= bill_papers.WORDS.keys()
    assert {*METHODS.values(), UNTIL_CLEARED} <= receipt_papers.WORDS.keys()


def test_dates_and_charges_in_marathi_and_hindi() -> None:
    marathi, hindi = Language.MARATHI, Language.HINDI
    assert day_name(date(2026, 9, 5), marathi) == "5 सप्टेंबर 2026"
    assert span_name(date(2026, 10, 1), date(2026, 12, 31), hindi) == "अक्टूबर से दिसंबर 2026"
    assert span_name(date(2026, 12, 1), date(2027, 1, 31), marathi) == ("डिसेंबर 2026 ते जानेवारी 2027")
    share = {"times": "3", "total": "3400", "weight": "1", "of_all": "8"}
    assert how_charged(share, marathi) == "₹3,400 च्या 8 समान भागांपैकी एक, 3 वेळा"


# Drawing


def a_paper(**more: Any) -> Paper:
    values: dict[str, Any] = {
        "society": Letterhead("हरित उपवन संस्था", ["Thane"]),
        "title": "Bill",
        "number": "BL/2026-27/00011",
        "dated": date(2026, 12, 1),
        "footer": "Made by the program.",
    }
    return Paper(**values | more)


def test_a_paper_is_the_same_file_each_time() -> None:
    full = a_paper(
        warning="Cancelled",
        facts=[("Billed to", "क्षितिज श्रीवास्तव")],
        amount=Highlight("To be paid", "₹7,061", "by 5 Dec 2026"),
        tables=[Table(["a", "b", "c"], [["x", "y", "1"]] * 90, sums=[Sum("all", "90", True)])],
        notes=[Note("One\ntwo", "How to pay")],
    )
    content = draw(full)
    assert content.startswith(b"%PDF-")
    assert content == draw(full)
    # The font travels with the program.
    assert b"NotoSans-Regular" in content


def test_marathi_and_hindi_have_all_their_letters() -> None:
    """A missing letter would be drawn as an empty box, which the compiler reports."""
    text = "क्षितिज श्रीवास्तव, ज्ञानेश्वर, सोसायटीची देयके, ₹१,२३४, ऱ्हास, ॲड. ळ"
    inputs = {"paper": json.dumps(asdict(a_paper(facts=[(text, text)])), default=str)}
    _, warnings = typst.compile_with_warnings(
        str(HERE / "paper.typ"),
        font_paths=[str(HERE / "fonts")],
        ignore_system_fonts=True,
        format="pdf",
        sys_inputs=inputs,
        pdf_standards=["ua-1"],
    )
    assert warnings == []


@pytest.mark.parametrize(
    "typed", ['#panic("x")', "$ *_ @a <b> `", '"]\\', "", "x" * 5000, "\u0000\u202e😀", "// /*"]
)
def test_what_people_typed_is_never_a_command(typed: str) -> None:
    table = Table([typed, typed], [[typed, typed]], title=typed, sums=[Sum(typed, typed)])
    assert draw(
        a_paper(
            society=Letterhead(typed, [typed]),
            warning=typed,
            facts=[(typed, typed)],
            amount=Highlight(typed, typed, typed),
            tables=[table],
            notes=[Note(typed, typed)],
        )
    ).startswith(b"%PDF-")


def test_the_name_of_the_file() -> None:
    assert file_name("Bill, made again", 'BL/2026-27/"1') == "Bill-made-again-BL-2026-27-1.pdf"


# Bills


def paper_of(billing: Billing, read: Any, of: str) -> Paper:
    with billing.town.app_db.society_transaction(context_for(billing.society), FakeAccess()) as uow:
        found: Paper = read(uow, uuid.UUID(of))
        return found


def rows(paper: Paper, at: int = 0) -> list[tuple[str, ...]]:
    return [tuple(row) for row in paper.tables[at].rows]


def test_a_bill_says_what_the_screen_says(billing: Billing) -> None:
    billing.issue("2026-04-01")
    billing.issue("2026-05-01")
    bill = billing.invoice("A-101", "2026-05-01")
    paper = paper_of(billing, read_bill_paper, bill["id"])
    assert (paper.title, paper.number, paper.warning) == ("Bill", bill["number"], None)
    assert ("Billed to", "Farah Khan") in paper.facts
    assert ("For", "May 2026") in paper.facts
    assert paper.amount
    assert paper.amount.value == rupees(Decimal(bill["payable"]))
    assert [(row[0], row[2]) for row in rows(paper)] == [
        (line["name"], figure(Decimal(line["amount"]))) for line in bill["lines"]
    ]
    assert [one.name for one in paper.tables[0].sums] == [
        "This bill", "Unpaid from before", "To be paid",
    ]  # fmt: skip
    # Each charge of the late bill has its own line.
    assert {row[1:3] for row in rows(paper, 1)} == {("11 Apr 2026 to 30 Apr 2026", "20")}
    assert len(rows(paper, 1)) == len(bill["interest"])
    assert paper.notes[0].text.startswith("Pay to account")


def test_a_bill_and_a_receipt_in_the_language_of_the_member(billing: Billing) -> None:
    billing.issue("2026-04-01")
    billing.issue("2026-05-01")
    payment = pay(billing, "cheque", "2026-05-08", ("A-101", "3500"))
    farah = billing.with_login(*FARAH)
    of_bill = f"/my-invoices/{billing.invoice('A-101', '2026-05-01')['id']}/pdf"
    of_receipt = f"/my-receipts/{payment['receipts'][0]['id']}/pdf"
    for path in (of_bill, of_receipt):
        files = {one: pdf(billing, f"{path}?language={one}", farah) for one in Language}
        assert {one.status_code for one in files.values()} == {200}
        assert len({one.content for one in files.values()}) == 3
        assert pdf(billing, path, farah).content == files[Language.ENGLISH].content
        # A header holds no Devanagari.
        assert files[Language.MARATHI].headers["content-disposition"].isascii()
        refused(pdf(billing, f"{path}?language=fr", farah), 422, "request.invalid")
    found = paper_of(
        billing,
        lambda uow, of: bill_paper(uow, read_invoice(uow, of), Language.MARATHI),
        billing.invoice("A-101", "2026-05-01")["id"],
    )
    assert (found.title, found.language) == ("बिल", "mr")
    assert ("कालावधी", "मे 2026") in found.facts
    assert "थकीत रकमेवरील व्याज" in {row[0] for row in rows(found)}
    # What the society typed stays as it is.
    assert found.notes[0].text.startswith("Pay to account")


def test_a_bill_with_gst_shows_both_halves(town: Town) -> None:
    billing = set_up(town, months=3, gst_method="whole")
    billing.head("Upkeep", {"method": "fixed", "amount": "4500"})
    billing.issue("2026-04-01")
    paper = paper_of(billing, read_bill_paper, billing.invoice("A-101", "2026-04-01")["id"])
    assert rows(paper, 1) == [
        ("Central GST", "999598", "8,000.00", "9%", "720.00"),
        ("State GST", "999598", "8,000.00", "9%", "720.00"),
    ]


def pdf(billing: Billing, path: str, who: Resident) -> Any:
    return who.inside(billing.society, "GET", path)


def test_people_get_only_their_own_papers(billing: Billing) -> None:
    billing.issue("2026-04-01")
    payment = pay(billing, "cash", "2026-04-08", ("A-101", "3500"), ("A-102", "3500"))
    farah = billing.with_login(*FARAH)
    receipts = {one["flat"]: one["id"] for one in payment["receipts"]}
    bills = {flat: billing.invoice(flat, "2026-04-01") for flat in ("A-101", "A-102")}
    for kind, ids in (
        ("invoices", {flat: bill["id"] for flat, bill in bills.items()}),
        ("receipts", receipts),
    ):
        found = pdf(billing, f"/my-{kind}/{ids['A-101']}/pdf", farah)
        assert found.status_code == 200
        assert found.headers["content-type"] == "application/pdf"
        assert found.content.startswith(b"%PDF-")
        other = f"{kind}/{ids['A-102']}/pdf"
        refused(pdf(billing, f"/my-{other}", farah), 404, "resource.not_found")
        refused(pdf(billing, f"/{other}", farah), 403, "access.denied")
        assert pdf(billing, f"/{other}", billing.books.accountant).status_code == 200
    named = pdf(billing, f"/my-invoices/{bills['A-101']['id']}/pdf", farah)
    assert named.headers["content-disposition"] == 'inline; filename="Bill-BL-2026-27-00001.pdf"'


# Receipts


def test_a_receipt_says_whether_it_counts(billing: Billing) -> None:
    billing.issue("2026-04-01")
    payment = pay(billing, "cheque", "2026-04-08", ("A-101", "4000"), ("A-102", "3500"))
    receipt = payment["receipts"][0]["id"]
    paper = paper_of(billing, read_receipt_paper, receipt)
    assert ("In words", "Rupees Four Thousand Only") in paper.facts
    assert ("Cheque number", "000123") in paper.facts
    assert ("Kept in advance", "₹500") in paper.facts
    assert [note.text for note in paper.notes] == [
        "Part of a payment of ₹7,500.",
        "This receipt counts once the bank has the money of the cheque.",
    ]
    bounce(billing, payment, "2026-04-15")
    paper = paper_of(billing, read_receipt_paper, receipt)
    assert paper.warning == "This receipt no longer counts."
    assert len(paper.notes) == 1


# Messages


def inbox(billing: Billing, who: Resident, query: str = "?category=finance") -> Any:
    return billing.read(f"/my-notifications{query}", who)


def test_owners_are_told_about_their_bills_and_receipts(billing: Billing) -> None:
    farah = billing.with_login(*FARAH)
    billing.issue("2026-04-01")
    (told,) = inbox(billing, farah)["items"]
    bill = billing.invoice("A-101", "2026-04-01")
    assert (told["title"], told["body"]) == (
        "Bill for April 2026", "A-101. ₹3,500 to be paid by 10 Apr 2026.",
    )  # fmt: skip
    assert (told["source_type"], told["source_id"]) == ("billing.invoice", bill["id"])
    payment = pay(billing, "cash", "2026-04-08", ("A-101", "9000"), ("A-102", "3500"))
    newest = inbox(billing, farah)["items"][0]
    receipt = payment["receipts"][0]
    assert (newest["title"], newest["body"]) == (
        "Receipt for ₹9,000", f"A-101, cash, {receipt['number']}.",
    )  # fmt: skip
    assert (newest["source_type"], newest["source_id"]) == ("payments.receipt", receipt["id"])
    billing.issue("2026-05-01")
    assert inbox(billing, farah)["items"][0]["body"] == "A-101. It is paid from your advance."
    assert inbox(billing, farah)["unread"] == 3
    # Whatever they are told about, they can open.
    for one in inbox(billing, farah)["items"]:
        kind = "invoices" if one["source_type"] == "billing.invoice" else "receipts"
        billing.read(f"/my-{kind}/{one['source_id']}", farah)
    # An alert shows neither the flat nor the amount.
    assert {one.text for one in billing.town.phones.alerts} <= {
        "Your society sent you a new bill.", "Your society gave you a receipt.",
    }  # fmt: skip


def test_only_the_present_owners_are_told(billing: Billing) -> None:
    farah = billing.with_login(*FARAH)
    billing.issue("2026-04-01")
    billing.own("A-101", "2026-05-01", "Gita Nair", "Hari Nair")
    gita = billing.with_login("Gita Nair", "9000000006")
    hari = billing.with_login("Hari Nair", "9000000007")
    billing.issue("2026-05-01")
    assert [one["title"] for one in inbox(billing, farah)["items"]] == ["Bill for April 2026"]
    for person in (gita, hari):
        (told,) = inbox(billing, person)["items"]
        assert told["title"] == "Bill for May 2026"
        billing.read(f"/my-invoices/{told['source_id']}", person)


def test_what_no_longer_counts_is_taken_out_of_the_messages(billing: Billing) -> None:
    farah = billing.with_login(*FARAH)
    billing.issue("2026-04-01")
    payment = pay(billing, "cheque", "2026-04-08", ("A-101", "3500"))
    assert "counts once the bank" in inbox(billing, farah)["items"][0]["body"]
    bounce(billing, payment, "2026-04-15", charge=False)
    assert [one["title"] for one in inbox(billing, farah)["items"]] == ["Bill for April 2026"]
    (item,) = billing.account("A-101")["open_items"]
    old = billing.invoice("A-101", "2026-04-01")["id"]
    billing.adjust("credit_note", "A-101", "2026-04-20", item_id=item["id"], cause="cancellation")
    assert inbox(billing, farah)["items"] == []
    assert paper_of(billing, read_bill_paper, old).warning == "This bill was cancelled."
    billing.issue("2026-04-01", bill_date="2026-04-20")
    (told,) = inbox(billing, farah)["items"]
    assert paper_of(billing, read_bill_paper, told["source_id"]).title == "Bill, made again"


def test_one_kind_of_message_is_read_apart_from_the_others(billing: Billing) -> None:
    farah = billing.with_login(*FARAH)
    billing.issue("2026-04-01")
    newest = inbox(billing, farah)["items"][0]["id"]
    read = {"up_to": newest, "category": "community"}
    farah.inside(billing.society, "POST", "/my-notifications/read", read)
    assert inbox(billing, farah)["unread"] == 1
    assert inbox(billing, farah, "?category=community") == {
        "items": [], "unread": 0, "next_cursor": None,
    }  # fmt: skip
    farah.inside(billing.society, "POST", "/my-notifications/read", {**read, "category": "finance"})
    assert inbox(billing, farah)["unread"] == 0
