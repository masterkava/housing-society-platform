"""HTTP behaviour: errors, request ids, access, isolation, idempotency and pagination."""

import json
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Any

import pytest
from fastapi import FastAPI
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import Range

from app.core.access import DenyAll
from app.core.database import Database, SocietyUnitOfWork
from app.core.events import Received
from app.core.http import ApiServices, StrictRoute, declared_permission, in_society
from app.core.records import get_row
from app.core.tables import Job, OutboxDispatch
from app.entrypoints.api import create_app
from app.entrypoints.composition import build_vault
from app.modules.access.api.dependencies import AccessHttp
from app.modules.access.domain.catalogue import PERMISSIONS
from app.modules.access.infrastructure.tables import RoleAssignment, SocietyMembership
from app.modules.accounting.application.books import (
    AccountDetails,
    InvestmentDetails,
    add_account,
    save_investment,
    start_books,
)
from app.modules.accounting.application.common import Books, periods_of, years_of
from app.modules.accounting.application.periods import ask_to_close, open_period
from app.modules.accounting.application.vouchers import (
    VoucherDetails,
    save_voucher,
    submit_voucher,
)
from app.modules.accounting.domain.charts import ChartKey
from app.modules.accounting.domain.ledger import AccountType, EntryType, Line, MoneyKind
from app.modules.accounting.infrastructure.tables import CloseRequest, Period
from app.modules.announcements.application.notices import NoticeDue, NoticeSender
from app.modules.audit.infrastructure.tables import AuditRecord
from app.modules.audit.public import Change, record_audit
from app.modules.billing.application.adjustments import AdjustmentDetails, prepare_adjustment
from app.modules.billing.application.runs import (
    BillBatchDue,
    BillIssuer,
    RunDetails,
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
from app.modules.billing.domain.charges import AppliesTo, Fixed, Per, Purpose
from app.modules.billing.domain.settling import Order
from app.modules.billing.infrastructure.tables import (
    Adjustment,
    BillRun,
    ChargeHead,
    Invoice,
    InvoiceLine,
    Note,
    OpenItem,
    ReceivableAccount,
)
from app.modules.committee.infrastructure.tables import OfficeHolding
from app.modules.expenses.application.bills import (
    BillDetails,
    LineInput,
    ask_to_cancel_bill,
    save_bill,
    submit_bill,
)
from app.modules.expenses.application.budgets import BudgetLine, save_budget, submit_budget
from app.modules.expenses.application.payments import (
    PaymentDetails,
    ask_to_cancel_payment,
    prepare_payment,
)
from app.modules.expenses.application.policy import Rules, propose_policy
from app.modules.expenses.application.vendors import VendorDetails, add_vendor, propose_bank
from app.modules.expenses.infrastructure.tables import (
    Budget,
    ExpensePolicy,
    PaymentVoucher,
    VendorInvoice,
)
from app.modules.identity.api.dependencies import IdentityHttp
from app.modules.identity.infrastructure.tables import UserAccount, UserSession
from app.modules.notifications.infrastructure.tables import Delivery
from app.modules.notifications.public import NewMessage, tell_members
from app.modules.payments.application.bank_accounts import add_bank_account
from app.modules.payments.application.matching import Together, match_by_hand
from app.modules.payments.application.reconciling import submit_reconciliation, undo_start
from app.modules.payments.application.recording import (
    NewPayment,
    Share,
    ask_to_cancel,
    record_payment,
)
from app.modules.payments.application.statements import NewStatement, import_statement
from app.modules.payments.infrastructure.bank_tables import (
    BankStatement,
    Reconciliation,
    ReconciliationMatch,
    StatementLine,
)
from app.modules.payments.infrastructure.tables import Receipt
from app.modules.people.infrastructure.tables import ContactPoint, Party, Representation
from app.modules.platform.infrastructure.tables import SocietyRegistration
from app.modules.privacy.domain.retention import OldKind
from app.modules.privacy.infrastructure.tables import DeletionRule
from app.modules.property.infrastructure.tables import Occupancy
from app.modules.society.infrastructure.tables import Unit
from app.modules.visitors.infrastructure.helper_tables import HelperFlat
from devtools.local_files import LocalFiles
from devtools.local_settings import local_settings
from tests.conftest import FakeAccess, FakeClock, add_member, context_for, session_id_of
from tests.files import PDF, send_file

USER = uuid.uuid7()
STRANGER = uuid.uuid7()
VAULT = build_vault(local_settings("ci", "", ""))


@pytest.fixture
def services(app_db: Database, access: FakeAccess, clock: FakeClock) -> ApiServices:
    return ApiServices(app_db, access, access, clock)


@pytest.fixture
def api(
    services: ApiServices, identity: IdentityHttp, access_http: AccessHttp, files: LocalFiles
) -> FastAPI:
    app = create_app(services, identity, access_http, files=files.storage())
    files.serve(app)
    return app


@pytest.fixture
def client(
    api: FastAPI, access: FakeAccess, society_a: uuid.UUID, society_b: uuid.UUID
) -> TestClient:
    """Signed in as a member of society A only."""
    access.memberships |= {(USER, society_a), (STRANGER, society_b)}
    # Not used as a context manager: that would close the shared pool at the end.
    return TestClient(api, headers={"Authorization": f"Bearer {USER}"})


def base(society_id: uuid.UUID) -> str:
    return f"/api/v1/societies/{society_id}"


def start_check(client: TestClient, society_id: uuid.UUID, key: str = "key-00000001") -> Response:
    response: Response = client.post(
        f"{base(society_id)}/system-checks", headers={"Idempotency-Key": key}
    )
    return response


def assert_problem(response: Response, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status, response.text
    assert response.headers["content-type"] == "application/problem+json"
    body: dict[str, Any] = response.json()
    assert (body["status"], body["code"]) == (status, code)
    assert body["request_id"] == response.headers["x-request-id"]
    return body


def count(database: Database, society_id: uuid.UUID, table: Any) -> int:
    with database.society_transaction(context_for(society_id), FakeAccess()) as uow:
        return uow.session.execute(select(func.count()).select_from(table)).scalar_one()


# Rules that hold for every operation, taken from the application itself


def all_operations(api: FastAPI) -> Iterator[tuple[str, str, dict[str, Any]]]:
    for path, methods in api.openapi()["paths"].items():
        for method, operation in methods.items():
            yield method.upper(), path, operation


SOCIETY_PREFIX = "/api/v1/societies/{society_id}/"

# Operations that must work before anybody is signed in. Adding one here needs a security review.
OPEN_OPERATIONS = {
    "requestSignInCode",
    "signInWithCode",
    "signInWithPassword",
    "refreshSession",
    "signOut",
}


def operations(api: FastAPI) -> Iterator[tuple[str, str, dict[str, Any]]]:
    """Those inside a society."""
    return (found for found in all_operations(api) if found[1].startswith(SOCIETY_PREFIX))


def test_every_operation_outside_a_society_needs_sign_in_or_is_listed(
    api: FastAPI, client: TestClient, access: FakeAccess
) -> None:
    # A known user whose session has ended.
    access.signed_out.add(USER)
    for method, path, operation in all_operations(api):
        if path.startswith(SOCIETY_PREFIX) or operation["operationId"] in OPEN_OPERATIONS:
            continue
        assert path.startswith("/api/v1/me"), path
        for token in ("", "Bearer x", f"Bearer {USER}"):
            response = client.request(
                method, path.format_map(AnyId()), headers={"Authorization": token}
            )
            assert response.status_code == 401, path
    listed = {operation["operationId"] for _, _, operation in all_operations(api)}
    assert listed >= OPEN_OPERATIONS


def test_a_signed_out_person_is_refused_at_once(
    client: TestClient, access: FakeAccess, society_a: uuid.UUID
) -> None:
    assert client.get(f"{base(society_a)}/audit-records").status_code == 200
    access.signed_out.add(USER)
    refused = client.get(f"{base(society_a)}/audit-records")
    assert_problem(refused, 401, "auth.not_signed_in")


# For each operation that takes the id of an object: how to create such an object.
# A new operation without an entry fails test_every_operation_hides_objects_of_other_societies.
Factory = Callable[[TestClient, uuid.UUID, Database], Any]


def an_invitation(client: TestClient, society: uuid.UUID, _: Database) -> Any:
    body = BODIES["createInvitation"]
    return client.post(f"{base(society)}/invitations", json=body).json()["id"]


def an_appointment(client: TestClient, society: uuid.UUID, database: Database) -> Any:
    member = add_member(database, society, uuid.uuid7())
    body = BODIES["proposeRoleAssignment"] | {"membership_id": str(member)}
    return client.post(f"{base(society)}/role-assignments", json=body).json()["id"]


def a_proposal(client: TestClient, society: uuid.UUID, database: Database) -> Any:
    """Made by somebody else, so that the caller may decide."""
    member, assignment_id = add_member(database, society, uuid.uuid7()), uuid.uuid7()
    with database.society_transaction(context_for(society), FakeAccess()) as uow:
        uow.session.add(
            RoleAssignment(
                id=assignment_id,
                society_id=society,
                membership_id=member,
                role="facility_manager",
                status="proposed",
                reason="test",
                proposed_by=uuid.uuid7(),
                proposed_at=FakeClock().now(),
            )
        )
    return assignment_id


def a_node(client: TestClient, society: uuid.UUID, _: Database) -> Any:
    body = BODIES["createStructureNode"]
    return client.post(f"{base(society)}/structure-nodes", json=body).json()["id"]


def a_unit(client: TestClient, society: uuid.UUID, _: Database) -> Any:
    body = {"items": [{"label": f"A-{uuid.uuid4().hex[:8]}"}]}
    return client.post(f"{base(society)}/units", json=body).json()["items"][0]["id"]


def a_party(client: TestClient, society: uuid.UUID, _: Database) -> Any:
    return client.post(f"{base(society)}/parties", json=BODIES["createParty"]).json()["id"]


def a_contact(client: TestClient, society: uuid.UUID, _: Database) -> Any:
    party = client.post(f"{base(society)}/parties", json=BODIES["createParty"]).json()
    return party["contacts"][0]["id"]


def a_representation(client: TestClient, society: uuid.UUID, database: Database) -> Any:
    """Proposed by somebody else, so that the caller may decide."""
    row_id = uuid.uuid7()
    parties = [uuid.UUID(a_party(client, society, database)) for _ in range(2)]
    with database.society_transaction(context_for(society), FakeAccess()) as uow:
        uow.session.add(
            Representation(
                id=row_id,
                society_id=society,
                representative_id=parties[0],
                represented_id=parties[1],
                basis="guardian",
                powers=["manage_household"],
                document="order",
                period=Range(date(2027, 1, 1), None),
                status="proposed",
                proposed_by=uuid.uuid7(),
                proposed_at=FakeClock().now(),
            )
        )
    return row_id


def my_contact(client: TestClient, society: uuid.UUID, database: Database) -> Any:
    """Of the stranger, who asks for it in the test below."""
    contact = a_contact(client, society, database)
    with database.society_transaction(context_for(society), FakeAccess()) as uow:
        member = uow.session.scalar(
            select(SocietyMembership.id).where(SocietyMembership.user_account_id == STRANGER)
        )
        # Instead of the entry that the stranger's office needed.
        uow.session.execute(
            update(Party).where(Party.membership_id == member).values(membership_id=None)
        )
        party = select(ContactPoint.party_id).where(ContactPoint.id == uuid.UUID(contact))
        uow.session.execute(
            update(Party).where(Party.id == party.scalar_subquery()).values(membership_id=member)
        )
    return contact


def register_of(client: TestClient, society: uuid.UUID, unit: Any) -> Any:
    return client.get(f"{base(society)}/units/{unit}/register").json()


def in_register(action: str, path: str, *found: str) -> Factory:
    """Does it for a new flat, and finds the id in the flat's register."""

    def make(client: TestClient, society: uuid.UUID, database: Database) -> Any:
        unit, person = a_unit(client, society, database), a_party(client, society, database)
        body = about(action, person)
        response = client.post(f"{base(society)}/units/{unit}/{path}", json=body)
        assert response.is_success, response.text
        value = register_of(client, society, unit)
        for name in found:
            value = value[name][0]
        return value["id"]

    return make


a_household = in_register("startOccupancy", "occupancies", "occupancies")


def at_home(path: str, body: dict[str, Any], *found: str) -> Factory:
    """Something of a household."""

    def make(client: TestClient, society: uuid.UUID, database: Database) -> Any:
        unit, person = a_unit(client, society, database), a_party(client, society, database)
        moved = about("startOccupancy", person)
        home = client.post(f"{base(society)}/units/{unit}/occupancies", json=moved).json()
        occupancy = home["occupancies"][0]["id"]
        sent = {**body, **({"party_id": person} if path == "delegations" else {})}
        response = client.post(f"{base(society)}/occupancies/{occupancy}/{path}", json=sent)
        assert response.is_success, response.text
        (row,) = register_of(client, society, unit)["occupancies"]
        return row[found[0]][-1][found[1]]

    return make


def a_deletion_rule(client: TestClient, society: uuid.UUID, database: Database) -> Any:
    """Proposed by somebody else, so that the caller may decide. One kind has one proposal."""
    row_id = uuid.uuid7()
    with database.society_transaction(context_for(society), FakeAccess()) as uow:
        taken = set(uow.session.scalars(select(DeletionRule.kind)))
        uow.session.add(
            DeletionRule(
                id=row_id,
                society_id=society,
                kind=next(kind for kind in OldKind if kind not in taken),
                days=365,
                advice="Lawyer, 2 January",
                status="proposed",
                proposed_at=FakeClock().now(),
                proposed_by=uuid.uuid7(),
            )
        )
    return row_id


def a_slot(client: TestClient, society: uuid.UUID, _: Database) -> Any:
    body = {"items": [{"label": f"P-{uuid.uuid4().hex[:8]}"}]}
    return client.post(f"{base(society)}/parking-slots", json=body).json()["items"][0]["id"]


def a_taken_slot(client: TestClient, society: uuid.UUID, database: Database) -> Any:
    slot, unit = a_slot(client, society, database), a_unit(client, society, database)
    body = {"unit_id": unit, "since": "2027-01-01"}
    assert client.post(f"{base(society)}/parking-slots/{slot}/allot", json=body).is_success
    return slot


def about(action: str, person: Any) -> dict[str, Any]:
    """The body of an operation, about this person."""
    text = json.dumps(BODIES[action]).replace(SOMEBODY, str(person))
    text = text.replace("NEW-NUMBER", uuid.uuid4().hex)
    return json.loads(text)  # type: ignore[no-any-return]


def a_term(client: TestClient, society: uuid.UUID, _: Database) -> Any:
    starts = date(2000, 1, 1) + timedelta(days=uuid.uuid4().int % 9000)
    body = {"starts_on": str(starts), "basis": "election"}
    return client.post(f"{base(society)}/committee-terms", json=body).json()["id"]


def an_office(client: TestClient, society: uuid.UUID, database: Database) -> Any:
    """Proposed by somebody else, so that the caller may decide."""
    row_id = uuid.uuid7()
    party = uuid.UUID(a_party(client, society, database))
    term = uuid.UUID(a_term(client, society, database))
    with database.society_transaction(context_for(society), FakeAccess()) as uow:
        uow.session.add(
            OfficeHolding(
                id=row_id,
                society_id=society,
                term_id=term,
                party_id=party,
                office="committee_member",
                kind="elected",
                status="proposed",
                reason="test",
                period=Range(date(2027, 1, 1), None),
                created_at=FakeClock().now(),
                created_by=uuid.uuid7(),
            )
        )
    return row_id


def an_owned_unit(client: TestClient, society: uuid.UUID, database: Database) -> Any:
    unit, owner = a_unit(client, society, database), a_party(client, society, database)
    body = about("transferOwnership", owner)
    assert client.post(f"{base(society)}/units/{unit}/ownership", json=body).is_success
    return unit


def an_application(*steps: tuple[str, str, dict[str, Any]], hand_in: bool = True) -> Factory:
    """Taken through these steps by the office."""

    def make(client: TestClient, society: uuid.UUID, database: Database) -> Any:
        unit = an_owned_unit(client, society, database)
        body = BODIES["createTenantApplication"] | {"hand_in": hand_in}
        url = f"{base(society)}/units/{unit}/tenant-applications"
        found = client.post(url, json=body).json()["id"]
        for method, path, sent in steps:
            url = f"{base(society)}/tenant-applications/{found}/{path}"
            response = client.request(method, url, json=sent)
            assert response.is_success, response.text
        return found

    return make


LETTER: tuple[str, str, dict[str, Any]] = ("POST", "confirm", {"document": "letter"})
CHECKED: list[tuple[str, str, dict[str, Any]]] = [
    ("PUT", "checks", {"kind": kind, "state": "done"})
    for kind in ("identity", "agreement", "police")
]
APPROVED = [LETTER, *CHECKED, ("POST", "approve", {"reason": "in order"})]


def in_books(make: Callable[[SocietyUnitOfWork, FakeClock], uuid.UUID]) -> Factory:
    """Somebody else keeps the books, so that the caller may decide."""

    def create(client: TestClient, society: uuid.UUID, database: Database) -> uuid.UUID:
        context = context_for(society, uuid.uuid7())
        with database.society_transaction(context, FakeAccess()) as uow:
            if not years_of(uow):
                start_books(uow, FakeClock(), ChartKey.COOPERATIVE, date(2026, 4, 1))
                for _ in range(4):
                    a_period("future", then=open_period)(uow, FakeClock())
            return make(uow, FakeClock())

    return create


def a_period(state: str, then: Callable[..., object] | None = None) -> Any:
    def find(uow: SocietyUnitOfWork, clock: FakeClock) -> uuid.UUID:
        (year,) = years_of(uow)
        found = next(row.id for row in periods_of(uow, year.id) if row.status == state)
        if then:
            then(uow, clock, found)
        return found

    return find


def the_next_to_close(uow: SocietyUnitOfWork, clock: FakeClock) -> uuid.UUID:
    waiting = select(CloseRequest).where(CloseRequest.status == "proposed")
    for request in uow.session.scalars(waiting):
        request.status = "withdrawn"
    uow.session.flush()
    (year,) = years_of(uow)
    found = next(row for row in periods_of(uow, year.id) if row.status != "closed")
    return found.id


def a_request_to_close(uow: SocietyUnitOfWork, clock: FakeClock) -> uuid.UUID:
    return ask_to_close(uow, clock, the_next_to_close(uow, clock), "checked").id


def a_request_of_the_caller(client: TestClient, society: uuid.UUID, database: Database) -> Any:
    period = in_books(the_next_to_close)(client, society, database)
    client.post(f"{base(society)}/accounting-periods/{period}/request-close", json=REASON)
    years = client.get(f"{base(society)}/financial-years").json()
    return next(one["id"] for one in years["requests"] if one["status"] == "proposed")


def a_closed_period(client: TestClient, society: uuid.UUID, database: Database) -> Any:
    request = in_books(a_request_to_close)(client, society, database)
    client.post(f"{base(society)}/close-requests/{request}/approve", json=REASON)
    return in_books(a_period("closed"))(client, society, database)


def an_account(code: str) -> Any:
    def find(uow: SocietyUnitOfWork, _: FakeClock) -> uuid.UUID:
        return next(row.id for row in Books(uow).accounts.values() if row.code == code)

    return find


def a_fund(uow: SocietyUnitOfWork, _: FakeClock) -> uuid.UUID:
    return next(row.id for row in Books(uow).funds.values() if not row.general)


def a_general_fund(uow: SocietyUnitOfWork, _: FakeClock) -> uuid.UUID:
    return Books(uow).general.id


def a_deposit(uow: SocietyUnitOfWork, clock: FakeClock) -> uuid.UUID:
    day, later = date(2027, 1, 1), date(2028, 1, 1)
    reference, money = uuid.uuid4().hex, Decimal(5000)
    fund = Books(uow).general.id
    details = InvestmentDetails(
        fund, "Bank", reference, money, Decimal(7), day, later, "cumulative"
    )
    return save_investment(uow, clock, details).id


def a_voucher(*, submit: bool) -> Any:
    def make(uow: SocietyUnitOfWork, clock: FakeClock) -> uuid.UUID:
        books, ten = Books(uow), Decimal(10)
        (year,) = years_of(uow)
        month = next(row for row in periods_of(uow, year.id) if row.status == "open")
        lines = [
            Line(an_account("1020")(uow, clock), books.general.id, debit=ten),
            Line(an_account("4130")(uow, clock), books.general.id, credit=ten),
        ]
        details = VoucherDetails(
            EntryType.ORDINARY, month.ends_on, "Old newspapers", None, None, lines
        )
        row = save_voucher(uow, clock, details)
        if submit:
            submit_voucher(uow, clock, row.id)
        return row.id

    return make


def a_receivable_account(client: TestClient, society: uuid.UUID, database: Database) -> Any:
    unit = uuid.UUID(a_unit(client, society, database))
    party = uuid.UUID(a_party(client, society, database))
    row_id = uuid.uuid7()
    with database.society_transaction(context_for(society), FakeAccess()) as uow:
        uow.session.add(
            ReceivableAccount(
                id=row_id,
                society_id=society,
                kind="member",
                party_id=party,
                unit_id=unit,
                opened_on=date(2027, 1, 1),
                created_at=FakeClock().now(),
            )
        )
    return row_id


def a_charge(uow: SocietyUnitOfWork, clock: FakeClock) -> uuid.UUID:
    """The society bills 100 rupees a month to every flat."""
    head = uow.session.scalar(select(ChargeHead.id).limit(1))
    if head:
        return head
    since, books = date(2026, 4, 1), Books(uow)
    policy = PolicyDetails(
        since, 1, 9, 0, Decimal(12), Order.PRINCIPAL_FIRST, False, None, Decimal(0), None, "test"
    )
    save_policy(uow, clock, policy)
    income = an_account("4010")(uow, clock)
    details = HeadDetails(
        "Upkeep", Purpose.OTHER, books.general.id, income, True, True, 1, active=True
    )
    head = save_head(uow, clock, details).id
    rule = Fixed(method="fixed", amount=Decimal(100))
    price = ChargePolicyDetails(since, None, Per.MONTH, rule, AppliesTo(), "test")
    add_charge_policy(uow, clock, head, price, ())
    return head


def a_run(uow: SocietyUnitOfWork, clock: FakeClock, unit: uuid.UUID) -> uuid.UUID:
    """For this flat alone. Whatever was open before is dropped."""
    a_charge(uow, clock)
    uow.session.execute(
        update(BillRun).where(BillRun.status != "issued").values(status="withdrawn")
    )
    day = uow.session.scalar(LATEST_OPEN_DAY)
    assert day
    others = uow.session.scalars(select(Unit.id).where(Unit.id != unit)).all()
    owned_since = date(2027, 1, 1)
    details = RunDetails("regular", owned_since, None, day, None, (), others, None)
    return prepare_run(uow, clock, details).id


def a_bill_run(*steps: str) -> Factory:
    """Prepared by somebody else for one new flat."""

    def make(client: TestClient, society: uuid.UUID, database: Database) -> uuid.UUID:
        unit = uuid.UUID(an_owned_unit(client, society, database))

        def prepare(uow: SocietyUnitOfWork, clock: FakeClock) -> uuid.UUID:
            run = a_run(uow, clock, unit)
            if steps:
                submit_run(uow, clock, run)
            return run

        run: uuid.UUID = in_books(prepare)(client, society, database)
        if "issue" in steps:
            assert client.post(f"{base(society)}/bill-runs/{run}/approve").is_success
            with database.society_transaction(context_for(society), FakeAccess()) as uow:
                issuer = BillIssuer(FakeClock())
                received = Received(uuid.uuid7(), BillBatchDue(run_id=run), FakeClock().now())
                (issuer.give_up if "stop" in steps else issuer.handle)(uow, received)
        return run

    return make


def an_invoice(client: TestClient, society: uuid.UUID, database: Database) -> uuid.UUID:
    run = a_bill_run("submit", "issue")(client, society, database)
    with database.society_transaction(context_for(society), FakeAccess()) as uow:
        query = select(Invoice.id).where(Invoice.run_id == run).order_by(Invoice.id.desc())
        return uow.session.scalars(query.limit(1)).one()


def an_adjustment(kind: str = "credit_note", *, approved: bool = False) -> Factory:
    def make(client: TestClient, society: uuid.UUID, database: Database) -> uuid.UUID:
        invoice = an_invoice(client, society, database)

        def prepare(uow: SocietyUnitOfWork, clock: FakeClock) -> uuid.UUID:
            bill = get_row(uow, Invoice, invoice)
            line = uow.session.scalars(
                select(InvoiceLine).where(
                    InvoiceLine.invoice_id == invoice, InvoiceLine.kind == "charge"
                )
            ).one()
            item = uow.session.scalars(select(OpenItem).where(OpenItem.source_id == invoice)).one()
            new = AdjustmentDetails(
                kind,
                bill.account_id,
                bill.bill_date,
                "test",
                item_id=item.id,
                cause="waiver",
                amounts={line.component_id: Decimal(10)},
            )
            return prepare_adjustment(uow, clock, new).id

        found: uuid.UUID = in_books(prepare)(client, society, database)
        if approved:
            assert client.post(f"{base(society)}/adjustments/{found}/approve").is_success
        return found

    return make


def a_write_off(client: TestClient, society: uuid.UUID, database: Database) -> uuid.UUID:
    """A write-off that another treasurer agreed to."""
    found: uuid.UUID = an_adjustment("write_off", approved=True)(client, society, database)
    with database.society_transaction(context_for(society), FakeAccess()) as uow:
        values = {"decided_by": uuid.uuid7()}
        uow.session.execute(update(Adjustment).where(Adjustment.id == found).values(values))
    return found


def a_note(client: TestClient, society: uuid.UUID, database: Database) -> uuid.UUID:
    found = an_adjustment(approved=True)(client, society, database)
    with database.society_transaction(context_for(society), FakeAccess()) as uow:
        note = get_row(uow, Adjustment, found).note_id
        assert note
        return note


def a_payment(method: str = "cash", *, cancel: bool = False) -> Factory:
    """Taken by somebody else, for a new flat. A bank transfer is not recognised yet."""

    def make(client: TestClient, society: uuid.UUID, database: Database) -> uuid.UUID:
        account = a_receivable_account(client, society, database)

        def record(uow: SocietyUnitOfWork, clock: FakeClock) -> uuid.UUID:
            a_charge(uow, clock)
            day = uow.session.scalar(LATEST_OPEN_DAY)
            assert day
            ten, code = Decimal(10), {"cash": "1010", "bank_transfer": "1020"}.get(method)
            new = NewPayment(
                method=method,
                amount=ten,
                received_on=day,
                shares=[] if method == "bank_transfer" else [Share(ten, account_id=account)],
                reference=uuid.uuid4().hex,
                cheque_date=day if method == "cheque" else None,
                money_account_id=an_account(code)(uow, clock) if code else None,
            )
            payment = record_payment(uow, clock, new)
            if cancel:
                ask_to_cancel(uow, clock, payment.id, "typed twice")
            return payment.id

        payment: uuid.UUID = in_books(record)(client, society, database)
        return payment

    return make


def a_receipt(client: TestClient, society: uuid.UUID, database: Database) -> uuid.UUID:
    payment = a_payment()(client, society, database)
    with database.society_transaction(context_for(society), FakeAccess()) as uow:
        return uow.session.scalars(select(Receipt.id).where(Receipt.payment_id == payment)).one()


def of_the_caller(make: Factory, table: Any) -> Factory:
    """The flat of this document belongs to the stranger, who asks for it in the test below."""

    def create(client: TestClient, society: uuid.UUID, database: Database) -> uuid.UUID:
        found = make(client, society, database)
        with database.society_transaction(context_for(society), FakeAccess()) as uow:
            account = get_row(uow, ReceivableAccount, get_row(uow, table, found).account_id)
            member = select(SocietyMembership.id).where(
                SocietyMembership.user_account_id == STRANGER
            )
            member_id = uow.session.scalar(member)
            party = update(Party)
            uow.session.execute(
                party.where(Party.membership_id == member_id).values(membership_id=None)
            )
            uow.session.execute(
                party.where(Party.id == account.party_id).values(membership_id=member_id)
            )
            return account.id if table is Adjustment else found

    return create


def an_entry(client: TestClient, society: uuid.UUID, database: Database) -> Any:
    voucher = in_books(a_voucher(submit=True))(client, society, database)
    return client.post(f"{base(society)}/vouchers/{voucher}/post").json()["entry_id"]


def an_upload(client: TestClient, society: uuid.UUID, _: Database) -> Any:
    """Sent, and not checked yet."""
    return send_file(client, base(society), PDF, check=False)


def a_file(client: TestClient, society: uuid.UUID, _: Database) -> Any:
    return send_file(client, base(society), PDF)


def a_document(client: TestClient, society: uuid.UUID, database: Database) -> Any:
    body = {**DOCUMENT, "file_id": a_file(client, society, database)}
    response = client.post(f"{base(society)}/documents", json=body)
    assert response.is_success, response.text
    return response.json()["id"]


def a_notification(client: TestClient, society: uuid.UUID, database: Database) -> uuid.UUID:
    """To the stranger, who asks for it in the test below."""
    with database.society_transaction(context_for(society), FakeAccess()) as uow:
        values = {"title": "Water", "summary": "No water today"}
        new = NewMessage("announcements.notice", values, "test.thing", uuid.uuid7())
        tell_members(uow, FakeClock(), new, [STRANGER])
        return (
            uow.session.scalars(
                select(Delivery.id).where(Delivery.channel == "in_app").order_by(Delivery.id.desc())
            ).first()
            or uuid.uuid7()
        )


def a_vendor(uow: SocietyUnitOfWork, clock: FakeClock) -> uuid.UUID:
    details = VendorDetails("business", False, None, None, None, 15)
    name = f"Vendor {uuid.uuid4().hex}"
    return add_vendor(uow, clock, VAULT, name, details).vendor.id


def a_vendor_bank(uow: SocietyUnitOfWork, clock: FakeClock) -> uuid.UUID:
    vendor = a_vendor(uow, clock)
    return propose_bank(uow, clock, VAULT, vendor, "Bright", "123456789", "EXMP0000001").id


def a_proposed_policy(uow: SocietyUnitOfWork, clock: FakeClock) -> uuid.UUID:
    before = update(ExpensePolicy).where(ExpensePolicy.status == "proposed")
    uow.session.execute(before.values(status="refused"))
    propose_policy(uow, clock, Rules(), "meeting")
    return uow.session.scalars(
        select(ExpensePolicy.id).where(ExpensePolicy.status == "proposed")
    ).one()


def a_budget(*, submit: bool) -> Any:
    def make(uow: SocietyUnitOfWork, clock: FakeClock) -> uuid.UUID:
        before = update(Budget).where(Budget.status.in_(("draft", "submitted")))
        uow.session.execute(before.values(status="withdrawn"))
        (year,) = years_of(uow)
        fund = Books(uow).general.id
        line = BudgetLine(an_account("5060")(uow, clock), fund, Decimal(10))
        found = save_budget(uow, clock, year.id, [line], "meeting", 0).id
        if submit:
            submit_budget(uow, clock, found)
        return found

    return make


# What the document of a vendor went through. A step by the caller is one of the API.
def a_vendor_document(kind: str, *steps: str) -> Factory:
    """Prepared by somebody else. Of `second`, somebody else approved it already."""
    table: Any = {"bills": VendorInvoice, "payments": PaymentVoucher}[kind]

    def make(client: TestClient, society: uuid.UUID, database: Database) -> uuid.UUID:
        file = uuid.UUID(send_file(client, base(society), PDF)) if "file" in steps else None

        def prepare(uow: SocietyUnitOfWork, clock: FakeClock) -> uuid.UUID:
            found: VendorInvoice | PaymentVoucher
            vendor, fund, ten = a_vendor(uow, clock), Books(uow).general.id, Decimal(10)
            day = uow.session.scalar(LATEST_OPEN_DAY)
            assert day
            if kind == "bills":
                line = LineInput(an_account("5060")(uow, clock), fund, ten)
                found = save_bill(uow, clock, BillDetails(vendor, "1", day, "Lamp", [line], ten))
                found.file_id = file
                if "submit" in steps or "second" in steps:
                    submit_bill(uow, clock, found.id)
            else:
                cash = an_account("1010")(uow, clock)
                details = PaymentDetails(
                    "advance", "cash", cash, "Lamp", vendor, fund_id=fund, amount=ten
                )
                found = prepare_payment(uow, clock, details)
            if "second" in steps:
                found.second_reasons = ["above_limit"]
            return found.id

        def ask(uow: SocietyUnitOfWork, clock: FakeClock) -> uuid.UUID:
            day = uow.session.scalar(LATEST_OPEN_DAY)
            assert day
            act = ask_to_cancel_bill if kind == "bills" else ask_to_cancel_payment
            return act(uow, clock, found, day, "typed twice").id

        found: uuid.UUID = in_books(prepare)(client, society, database)
        with database.society_transaction(context_for(society), FakeAccess()) as uow:
            day = str(uow.session.scalar(LATEST_OPEN_DAY))
        for step in steps:
            if step == "ask":
                in_books(ask)(client, society, database)
            elif step in ("approve", "record-paid"):
                body = {"paid_on": day} if step == "record-paid" else None
                url = f"{base(society)}/vendor-{kind}/{found}/{step}"
                response = client.post(url, json=body)
                assert response.is_success, response.text
        if "second" in steps:
            with database.society_transaction(context_for(society), FakeAccess()) as uow:
                get_row(uow, table, found).approved_by = uuid.uuid7()
        return found

    return make


def a_vendor_bill(*steps: str) -> Factory:
    return a_vendor_document("bills", *steps)


def a_vendor_payment(*steps: str) -> Factory:
    return a_vendor_document("payments", *steps)


def a_contract(client: TestClient, society: uuid.UUID, database: Database) -> Any:
    response = client.post(
        f"{base(society)}/maintenance-contracts",
        json={**CONTRACT, "file_id": a_file(client, society, database)},
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert response.is_success, response.text
    return response.json()["id"]


def a_notice(*steps: str, send: bool = False) -> Factory:
    """For everyone, which includes the stranger."""

    def make(client: TestClient, society: uuid.UUID, database: Database) -> Any:
        found = client.post(f"{base(society)}/notices", json=NOTICE).json()["id"]
        for step in steps:
            body = {"version": 1} if step == "publish" else None
            done = client.post(f"{base(society)}/notices/{found}/{step}", json=body)
            assert done.is_success, done.text
        if send:
            with database.society_transaction(context_for(society), FakeAccess()) as uow:
                due = NoticeDue(notice_id=uuid.UUID(found))
                NoticeSender(FakeClock()).handle(
                    uow, Received(uuid.uuid7(), due, FakeClock().now())
                )
        return found

    return make


def a_gate(client: TestClient, society: uuid.UUID, _: Database) -> Any:
    body = {"name": f"Gate {uuid.uuid4().hex[:8]}"}
    return client.post(f"{base(society)}/gates", json=body).json()["id"]


def from_gate(path: str, body: dict[str, Any]) -> Factory:
    """What a guard writes down, for a new household where that matters."""

    def make(client: TestClient, society: uuid.UUID, database: Database) -> Any:
        sent = dict(body)
        if path == "visits":
            with database.society_transaction(context_for(society), FakeAccess()) as uow:
                home = uuid.UUID(str(a_household(client, society, database)))
                unit = select(Occupancy.unit_id).where(Occupancy.id == home)
                sent["unit_id"] = str(uow.session.scalar(unit))
        response = client.post(
            f"{base(society)}/gate/{path}",
            json=sent,
            headers={"Idempotency-Key": uuid.uuid4().hex},
        )
        assert response.is_success, response.text
        return response.json()["id"]

    return make


def a_complaint(*steps: tuple[str, dict[str, Any]]) -> Factory:
    """Taken through these steps by the stranger, for a flat that they rent from somebody."""

    def make(client: TestClient, society: uuid.UUID, database: Database) -> Any:
        unit, party = an_owned_unit(client, society, database), a_party(client, society, database)
        moved = about("startOccupancy", party)
        assert client.post(f"{base(society)}/units/{unit}/occupancies", json=moved).is_success
        with database.society_transaction(context_for(society), FakeAccess()) as uow:
            member = uow.session.scalar(
                select(SocietyMembership.id).where(SocietyMembership.user_account_id == STRANGER)
            )
            change = update(Party)
            uow.session.execute(
                change.where(Party.membership_id == member).values(membership_id=None)
            )
            uow.session.execute(
                change.where(Party.id == uuid.UUID(party)).values(membership_id=member)
            )
        body = {**COMPLAINT, "unit_id": unit}
        headers = {"Idempotency-Key": uuid.uuid4().hex}
        response = client.post(f"{base(society)}/my-complaints", json=body, headers=headers)
        assert response.is_success, response.text
        found = response.json()["id"]
        for what, sent in steps:
            response = client.post(f"{base(society)}/complaints/{found}/{what}", json=sent)
            assert response.is_success, response.text
        return found

    return make


a_visit = from_gate("visits", {"kind": "guest", "visitor_name": "Ravi"})
an_incident = from_gate("incidents", {"kind": "other", "description": "The barrier is stuck"})


def a_pass(client: TestClient, society: uuid.UUID, database: Database) -> Any:
    home = a_household(client, society, database)
    url = f"{base(society)}/occupancies/{home}/visitor-passes"
    return client.post(url, json=BODIES["createVisitorPass"]).json()["id"]


def a_helper(client: TestClient, society: uuid.UUID, _: Database) -> Any:
    body = {"name": "Sunita", "kind": "maid"}
    return client.post(f"{base(society)}/helpers", json=body).json()["id"]


def a_helper_number(client: TestClient, society: uuid.UUID, database: Database) -> Any:
    a_helper(client, society, database)
    return client.get(f"{base(society)}/helpers").json()["items"][0]["number"]


def a_helper_link(client: TestClient, society: uuid.UUID, database: Database) -> Any:
    home = a_household(client, society, database)
    url = f"{base(society)}/occupancies/{home}/helpers"
    return client.post(url, json=BODIES["addMyHelper"]).json()["id"]


def a_unit_with_people(client: TestClient, society: uuid.UUID, database: Database) -> Any:
    home = uuid.UUID(str(a_household(client, society, database)))
    with database.society_transaction(context_for(society), FakeAccess()) as uow:
        return uow.session.scalar(select(Occupancy.unit_id).where(Occupancy.id == home))


def a_proposed_helper(client: TestClient, society: uuid.UUID, database: Database) -> Any:
    link = a_helper_link(client, society, database)
    with database.society_transaction(context_for(society), FakeAccess()) as uow:
        change = update(HelperFlat).where(HelperFlat.id == uuid.UUID(link))
        uow.session.execute(change.values(status="proposed", started_at=None))
    return link


def a_working_helper(client: TestClient, society: uuid.UUID, database: Database) -> Any:
    link = a_helper_link(client, society, database)
    with database.society_transaction(context_for(society), FakeAccess()) as uow:
        found = select(HelperFlat.helper_id).where(HelperFlat.id == uuid.UUID(link))
        return uow.session.scalar(found)


def a_helper_inside(client: TestClient, society: uuid.UUID, database: Database) -> Any:
    helper = a_working_helper(client, society, database)
    url, headers = f"{base(society)}/gate/helpers/{helper}/enter", {"Idempotency-Key": f"{helper}"}
    assert client.post(url, json={}, headers=headers).is_success
    return helper


def bank_file(day: date, *rows: tuple[str, str]) -> list[list[str]]:
    """What a bank exports, with these texts and amounts."""
    found, balance = [["Date", "Narration", "Debit", "Credit", "Balance"]], Decimal(0)
    for text, amount in rows:
        balance += Decimal(amount)
        sides = ["", amount] if Decimal(amount) > 0 else [amount.lstrip("-"), ""]
        found.append([f"{day:%d/%m/%Y}", text, *sides, str(balance)])
    return found


def a_bank_account(uow: SocietyUnitOfWork, clock: FakeClock) -> uuid.UUID:
    """A new one each time, because a statement cannot be added twice."""
    parent = an_account("1020")(uow, clock)
    code = str(9000 + len(Books(uow).accounts))
    heading = Books(uow).accounts[parent].parent_id
    details = AccountDetails(
        code, f"Bank {code}", AccountType.ASSET, heading, False, None, MoneyKind.BANK
    )
    ledger = add_account(uow, clock, details).id
    return add_bank_account(uow, clock, ledger, "Example Bank", "0001").id


def a_bank_statement(*rows: tuple[str, str], latest: bool = False) -> Any:
    def make(uow: SocietyUnitOfWork, clock: FakeClock) -> uuid.UUID:
        account = a_bank_account(uow, clock)
        day = uow.session.scalar(LATEST_OPEN_DAY) if latest else None
        file = bank_file(day or date(2026, 6, 30), *(rows or (("Interest", "10"),)))
        new = NewStatement(file)
        import_statement(uow, clock, account, new, "april.csv")
        return account

    return make


def of_that_account(table: Any, *rows: tuple[str, str], latest: bool = False) -> Any:
    """The latest statement, line or match of a new account."""

    def make(uow: SocietyUnitOfWork, clock: FakeClock) -> uuid.UUID:
        account = a_bank_statement(*rows, latest=latest)(uow, clock)
        if table is ReconciliationMatch:
            lines = select(StatementLine.id).where(StatementLine.bank_account_id == account)
            ids = uow.session.scalars(lines).all()
            (match,) = match_by_hand(uow, clock, account, [Together(ids, [])])
            found: uuid.UUID = match.id
            return found
        if table is Reconciliation:
            day = date(2026, 6, 30)
            return submit_reconciliation(uow, clock, account, day, "still to be entered").id
        query = select(table.id).where(table.bank_account_id == account)
        return uow.session.scalars(query.order_by(table.id.desc())).first() or uuid.uuid7()

    return make


def a_statement_to_remove(uow: SocietyUnitOfWork, clock: FakeClock) -> uuid.UUID:
    account = without_start(uow, clock)
    query = select(BankStatement.id).where(BankStatement.bank_account_id == account)
    return uow.session.scalars(query).one()


def without_start(uow: SocietyUnitOfWork, clock: FakeClock) -> uuid.UUID:
    account: uuid.UUID = a_bank_statement()(uow, clock)
    undo_start(uow, clock, account)
    return account


def a_completed_reconciliation(client: TestClient, society: uuid.UUID, database: Database) -> Any:
    found = in_books(of_that_account(Reconciliation))(client, society, database)
    done = client.post(f"{base(society)}/reconciliations/{found}/complete")
    assert done.is_success, done.text
    return found


def a_line_of_a_cheque(client: TestClient, society: uuid.UUID, database: Database) -> Any:
    make = of_that_account(StatementLine, ("Cheque deposit", "10"), latest=True)
    return in_books(make)(client, society, database)


AND_BACK = (("Wrong credit", "10"), ("Taken back", "-10"))

LATEST_OPEN_DAY = select(func.max(Period.ends_on)).where(Period.status == "open")
COMPLAINT = {"title": "The tap drips", "category": "plumbing", "place": "home"}
GIVEN = ("assign", {"assignee_id": str(STRANGER)})
PUT_RIGHT = ("resolve", {"note": "New washer"})

OBJECT_FACTORIES: dict[str, Factory] = {
    "getBankAccount": in_books(a_bank_account),
    "updateBankAccount": in_books(a_bank_account),
    "checkBankStatement": in_books(a_bank_account),
    "importBankStatement": in_books(a_bank_account),
    "listBankStatements": in_books(a_bank_account),
    "removeBankStatement": in_books(a_statement_to_remove),
    "listStatementLines": in_books(a_bank_statement()),
    "listOpenBookItems": in_books(a_bank_statement()),
    "matchBankLines": in_books(a_bank_statement()),
    "createBankMatches": in_books(a_bank_statement(*AND_BACK)),
    "undoBankMatch": in_books(of_that_account(ReconciliationMatch, *AND_BACK)),
    "recordPaymentFromLine": in_books(of_that_account(StatementLine)),
    "clearChequeFromLine": a_line_of_a_cheque,
    "proposeLineVouchers": in_books(a_bank_statement()),
    "checkBankStart": in_books(without_start),
    "setBankStart": in_books(without_start),
    "undoBankStart": in_books(a_bank_statement()),
    "getBankFigures": in_books(a_bank_statement()),
    "listReconciliations": in_books(a_bank_statement()),
    "submitReconciliation": in_books(a_bank_statement()),
    "getReconciliation": in_books(of_that_account(Reconciliation)),
    "withdrawReconciliation": in_books(of_that_account(Reconciliation)),
    "completeReconciliation": in_books(of_that_account(Reconciliation)),
    "returnReconciliation": in_books(of_that_account(Reconciliation)),
    "reopenReconciliation": a_completed_reconciliation,
    "getComplaint": a_complaint(),
    "openComplaintPhotos": a_complaint(),
    "commentOnComplaint": a_complaint(),
    "confirmComplaint": a_complaint(PUT_RIGHT),
    "reopenComplaint": a_complaint(PUT_RIGHT),
    "withdrawComplaint": a_complaint(),
    "shareComplaint": a_complaint(),
    "startComplaintWork": a_complaint(GIVEN),
    "holdComplaint": a_complaint(),
    "resolveComplaint": a_complaint(),
    "addComplaintNote": a_complaint(),
    "updateComplaint": a_complaint(),
    "assignComplaint": a_complaint(),
    "closeComplaint": a_complaint(),
    "getMaintenanceContract": a_contract,
    "updateMaintenanceContract": a_contract,
    "renewMaintenanceContract": a_contract,
    "closeMaintenanceContract": a_contract,
    "createMaintenanceContractLink": a_contract,
    "getNotice": a_notice(),
    "updateNotice": a_notice(),
    "submitNotice": a_notice(),
    "discardNotice": a_notice(),
    "returnNotice": a_notice("submit"),
    "publishNotice": a_notice(),
    "withdrawNotice": a_notice("publish"),
    "listNoticeRecipients": a_notice("publish", send=True),
    "getMyNotice": a_notice("publish", send=True),
    "readMyNotice": a_notice("publish", send=True),
    "finishUpload": an_upload,
    "getDocument": a_document,
    "updateDocument": a_document,
    "addDocumentVersion": a_document,
    "withdrawDocument": a_document,
    "createDocumentLink": a_document,
    "getDocumentContent": a_document,
    "moveVisit": a_visit,
    "answerVisit": a_visit,
    "enterOnPass": a_pass,
    "cancelVisitorPass": a_pass,
    "createVisitorPass": a_household,
    "saveDeliveryChoice": a_household,
    "updateGate": a_gate,
    "helperComesIn": a_working_helper,
    "helperLeaves": a_helper_inside,
    "addMyHelper": a_household,
    "joinHelper": a_household,
    "answerHelperProposal": a_proposed_helper,
    "saveHelperMessages": a_helper_link,
    "stopHelper": a_helper_link,
    "getHelperMonth": a_helper_link,
    "updateHelper": a_helper,
    "endHelper": a_helper,
    "addHelperFlat": a_helper,
    "removeHelperFlat": a_helper_link,
    "listHelperStays": a_helper,
    "closeIncident": an_incident,
    "readMyNotification": a_notification,
    "approveDeletionRule": a_deletion_rule,
    "refuseDeletionRule": a_deletion_rule,
    "stopDeletionRule": a_deletion_rule,
    "approveExpensePolicy": in_books(a_proposed_policy),
    "refuseExpensePolicy": in_books(a_proposed_policy),
    "getVendor": in_books(a_vendor),
    "updateVendor": in_books(a_vendor),
    "getVendorBank": in_books(a_vendor),
    "proposeVendorBank": in_books(a_vendor),
    "approveVendorBank": in_books(a_vendor_bank),
    "refuseVendorBank": in_books(a_vendor_bank),
    "getVendorBill": a_vendor_bill(),
    "createVendorBillLink": a_vendor_bill("file"),
    "updateVendorBill": a_vendor_bill(),
    "submitVendorBill": a_vendor_bill(),
    "withdrawVendorBill": a_vendor_bill("submit"),
    "approveVendorBill": a_vendor_bill("submit"),
    "rejectVendorBill": a_vendor_bill("submit"),
    "secondVendorBill": a_vendor_bill("second", "approve"),
    "requestVendorBillCancel": a_vendor_bill("submit", "approve"),
    "cancelVendorBill": a_vendor_bill("submit", "approve", "ask"),
    "refuseVendorBillCancel": a_vendor_bill("submit", "approve", "ask"),
    "getVendorPayment": a_vendor_payment(),
    "withdrawVendorPayment": a_vendor_payment(),
    "approveVendorPayment": a_vendor_payment(),
    "rejectVendorPayment": a_vendor_payment(),
    "secondVendorPayment": a_vendor_payment("second", "approve"),
    "recordVendorPaid": a_vendor_payment("approve"),
    "requestVendorPaymentCancel": a_vendor_payment("approve", "record-paid"),
    "cancelVendorPayment": a_vendor_payment("approve", "record-paid", "ask"),
    "refuseVendorPaymentCancel": a_vendor_payment("approve", "record-paid", "ask"),
    "submitBudget": in_books(a_budget(submit=False)),
    "withdrawBudget": in_books(a_budget(submit=True)),
    "approveBudget": in_books(a_budget(submit=True)),
    "rejectBudget": in_books(a_budget(submit=True)),
    "updateChargeHead": in_books(a_charge),
    "addChargePrice": in_books(a_charge),
    "previewCharge": in_books(a_charge),
    "listReadings": in_books(a_charge),
    "saveReadings": in_books(a_charge),
    "getBillRun": a_bill_run(),
    "changeBillRun": a_bill_run(),
    "submitBillRun": a_bill_run(),
    "withdrawBillRun": a_bill_run(),
    "rejectBillRun": a_bill_run("submit"),
    "approveBillRun": a_bill_run("submit"),
    "continueBillRun": a_bill_run("submit", "issue", "stop"),
    "getInvoice": an_invoice,
    "getInvoicePdf": an_invoice,
    "getBillingNote": a_note,
    "getAccountStatement": a_receivable_account,
    "withdrawAdjustment": an_adjustment(),
    "approveAdjustment": an_adjustment(),
    "rejectAdjustment": an_adjustment(),
    "secondAdjustment": a_write_off,
    "declineAdjustment": a_write_off,
    "getMyInvoice": of_the_caller(an_invoice, Invoice),
    "getMyInvoicePdf": of_the_caller(an_invoice, Invoice),
    "getMyBillingNote": of_the_caller(a_note, Note),
    "getPayment": a_payment(),
    "matchPayment": a_payment("bank_transfer"),
    "clearCheque": a_payment("cheque"),
    "bounceCheque": a_payment("cheque"),
    "requestPaymentCancel": a_payment(),
    "cancelPayment": a_payment(cancel=True),
    "refusePaymentCancel": a_payment(cancel=True),
    "getReceipt": a_receipt,
    "getReceiptPdf": a_receipt,
    "getMyReceipt": of_the_caller(a_receipt, Receipt),
    "getMyReceiptPdf": of_the_caller(a_receipt, Receipt),
    "getMyStatement": of_the_caller(an_adjustment(), Adjustment),
    "getReceivableAccount": a_receivable_account,
    "openPeriod": in_books(a_period("future")),
    "softClosePeriod": in_books(a_period("open")),
    "resumePeriod": in_books(a_period("soft_closed")),
    "getPeriodReadiness": in_books(a_period("open")),
    "requestPeriodClose": in_books(the_next_to_close),
    "requestPeriodReopen": a_closed_period,
    "approveCloseRequest": in_books(a_request_to_close),
    "rejectCloseRequest": in_books(a_request_to_close),
    "withdrawCloseRequest": a_request_of_the_caller,
    "updateAccount": in_books(an_account("4110")),
    "getAccountLedger": in_books(an_account("1020")),
    "listSubLedgers": in_books(an_account("1110")),
    "updateFund": in_books(a_fund),
    "updateDeposit": in_books(a_deposit),
    "getVoucher": in_books(a_voucher(submit=False)),
    "updateVoucher": in_books(a_voucher(submit=False)),
    "submitVoucher": in_books(a_voucher(submit=False)),
    "withdrawVoucher": in_books(a_voucher(submit=True)),
    "postVoucher": in_books(a_voucher(submit=True)),
    "rejectVoucher": in_books(a_voucher(submit=True)),
    "getJournalEntry": an_entry,
    "reverseJournalEntry": an_entry,
    "createTenantApplication": an_owned_unit,
    "getTenantApplication": an_application(),
    "updateTenantApplication": an_application(hand_in=False),
    "handInTenantApplication": an_application(hand_in=False),
    "confirmTenantApplication": an_application(),
    "withdrawTenantApplication": an_application(),
    "askTenantApplication": an_application(LETTER),
    "recordTenantCheck": an_application(LETTER),
    "approveTenantApplication": an_application(LETTER, *CHECKED),
    "rejectTenantApplication": an_application(LETTER),
    "recordMoveIn": an_application(*APPROVED),
    "recordNoShow": an_application(*APPROVED),
    "updateCommitteeTerm": a_term,
    "approveOfficeHolder": an_office,
    "rejectOfficeHolder": an_office,
    "endOfficeHolding": an_office,
    "getUnitRegister": a_unit,
    "transferOwnership": a_unit,
    "correctOwnership": in_register("transferOwnership", "ownership", "ownership"),
    "startOccupancy": a_unit,
    "endOccupancy": a_household,
    "saveLease": a_household,
    "addOccupant": a_household,
    "removeOccupant": at_home(
        "occupants",
        {"display_name": "Ravi", "relationship": "parent"},
        "occupants",
        "occupant_id",
    ),
    "countChildren": a_household,
    "addVehicle": a_household,
    "removeVehicle": at_home(
        "vehicles", {"kind": "car", "registration_number": "MH12ZZ0001"}, "vehicles", "id"
    ),
    "giveUnitPower": a_household,
    "takeUnitPower": at_home("delegations", {"power": "manage_vehicles"}, "delegations", "id"),
    "admitMember": a_unit,
    "endMember": in_register("admitMember", "members", "members"),
    "issueCertificate": a_unit,
    "endCertificate": in_register("issueCertificate", "share-certificates", "certificates"),
    "allotParkingSlot": a_slot,
    "releaseParkingSlot": a_taken_slot,
    "removeParkingSlot": a_slot,
    "removeUnit": a_unit,
    "getParty": a_party,
    "updateParty": a_party,
    "mergeParty": a_party,
    "addContactPoint": a_party,
    "recordIdentityDocument": a_party,
    "removeContactPoint": a_contact,
    "revealContactPoint": a_contact,
    "inviteParty": a_contact,
    "shareContactPoint": my_contact,
    "approveRepresentation": a_representation,
    "rejectRepresentation": a_representation,
    "endRepresentation": a_representation,
    "updateStructureNode": a_node,
    "removeStructureNode": a_node,
    "getUnit": a_unit,
    "updateUnit": a_unit,
    "measureUnit": a_unit,
    "getJob": lambda client, society, _: start_check(client, society).json()["id"],
    "cancelInvitation": an_invitation,
    "endMembership": lambda _, society, database: add_member(database, society, uuid.uuid7()),
    "approveRoleAssignment": a_proposal,
    "rejectRoleAssignment": a_proposal,
    "endRoleAssignment": an_appointment,
}

# Operations whose body names another object of the same society.
SECOND_OBJECT: dict[str, tuple[str, Factory]] = {
    "mergeParty": ("into", a_party),
    "addDocumentVersion": ("file_id", a_file),
    "allotParkingSlot": ("unit_id", a_unit),
    "addHelperFlat": ("unit_id", a_unit_with_people),
    "joinHelper": ("number", a_helper_number),
    "clearCheque": ("bank_account_id", in_books(an_account("1020"))),
}
# What an operation needs in its query.
DAYS = {
    "since": "2026-04-01",
    "until": "2026-06-30",
    "as_of": "2026-06-30",
    "start": "2026-04-01",
    "end": "2026-06-30",
    "starts_on": "2026-04-01",
    "q": "A-1",
    "month": "2027-01",
}
# In a body, this stands for a person of the society.
SOMEBODY = "00000000-0000-7000-8000-000000000001"

# A valid body for each operation inside a society that takes one.
REASON = {"reason": "as decided"}
OWNERSHIP = {
    "owners": [{"party_id": SOMEBODY}],
    "primary_party_id": SOMEBODY,
    "since": "2027-01-01",
    "basis": "resale",
}
APPLICATION = {
    "starts_on": "2027-02-01",
    "ends_on": "2027-12-31",
    "people": [{"name": "Lee Chen", "phone": "9000000001"}],
}
ENDS = {"on": "2027-02-01", **REASON}
VOUCHER = {"entry_date": "2026-05-31", "narration": "Tea", "lines": []}
FUND = {"name": "Painting fund", "purpose": "Painting the outside"}
DEPOSIT = {
    "fund_id": str(uuid.uuid7()),
    "bank": "Bank",
    "reference": "FD 1",
    "principal": "5000.00",
    "rate": "7.1",
    "starts_on": "2027-01-01",
    "matures_on": "2028-01-01",
    "interest": "cumulative",
}
CHARGE = {
    "name": "Lift",
    "purpose": "other",
    "fund_id": str(uuid.uuid7()),
    "income_account_id": str(uuid.uuid7()),
}
PRICE = {
    "starts_on": "2028-04-01",
    "per": "month",
    "rule": {"method": "fixed", "amount": "5"},
    "decision": "meeting",
}
ADJUSTMENT = {
    "kind": "transfer",
    "account_id": str(uuid.uuid7()),
    "on": "2026-05-01",
    **REASON,
}
BILL = {
    "vendor_id": SOMEBODY,
    "their_number": "1",
    "invoice_date": "2026-04-01",
    "narration": "Lamp",
    "lines": [],
    "total": "10.00",
}
CONTRACT: dict[str, Any] = {
    "kind": "lift",
    "covers": "Both lifts",
    "company": "Example Lifts",
    "starts_on": "2026-07-01",
    "ends_on": "2027-06-30",
}
NOTICE: dict[str, Any] = {
    "kind": "general",
    "title": "Painting begins",
    "body": "The outside walls are painted from Monday.",
    "audience": {"groups": ["everyone"]},
    "show_until": "2027-02-01",
}
DOCUMENT = {"title": "Bye-laws", "category": "bye_laws", "audience": "everyone"}
TAKEN_BACK = {"on": "2026-04-01", **REASON}
BODIES: dict[str, dict[str, Any]] = {
    "addBankAccount": {
        "ledger_account_id": SOMEBODY,
        "bank_name": "Example Bank",
        "number_end": "0001",
    },
    "updateBankAccount": {"bank_name": "Example Bank", "number_end": "0002", "version": 1},
    "checkBankStatement": {"rows": [["Date"]]},
    "importBankStatement": {
        "file_name": "april.csv",
        "rows": [
            ["Date", "Narration", "Debit", "Credit", "Balance"],
            ["30/06/2026", "Interest", "", "10", "10"],
        ],
    },
    "removeBankStatement": REASON,
    "createBankMatches": {"matches": [{}]},
    "recordPaymentFromLine": {"shares": []},
    "clearChequeFromLine": {"payment_id": SOMEBODY},
    "proposeLineVouchers": {
        "line_ids": [SOMEBODY],
        "account_id": SOMEBODY,
        "narration": "Interest",
    },
    "checkBankStart": {},
    "setBankStart": {},
    "submitReconciliation": {"as_of": "2026-06-30", "note": "still to be entered"},
    "returnReconciliation": REASON,
    "reopenReconciliation": REASON,
    "confirmPrivacyNotice": {"version": 1},
    "proposeDeletionRule": {"kind": "visitors", "days": 365, "advice": "Lawyer, 2 January"},
    "refuseDeletionRule": REASON,
    "stopDeletionRule": REASON,
    "proposeExpensePolicy": {"decision": "meeting"},
    "refuseExpensePolicy": REASON,
    "createVendor": {"name": "Bright"},
    "updateVendor": {"version": 1},
    "proposeVendorBank": {"holder": "Bright", "account": "123456789", "ifsc": "EXMP0000001"},
    "approveVendorBank": {"how": "called them"},
    "refuseVendorBank": REASON,
    "previewVendorBill": BILL,
    "createVendorBill": BILL,
    "updateVendorBill": {**BILL, "version": 1},
    "rejectVendorBill": REASON,
    "requestVendorBillCancel": TAKEN_BACK,
    "refuseVendorBillCancel": REASON,
    "prepareVendorPayment": {
        "kind": "advance",
        "method": "cash",
        "money_account_id": SOMEBODY,
        "purpose": "Lamp",
    },
    "rejectVendorPayment": REASON,
    "recordVendorPaid": {"paid_on": "2026-04-01"},
    "requestVendorPaymentCancel": TAKEN_BACK,
    "refuseVendorPaymentCancel": REASON,
    "saveBudget": {"year_id": SOMEBODY, "version": 0, "lines": []},
    "rejectBudget": REASON,
    "createMaintenanceContract": CONTRACT,
    "updateMaintenanceContract": {**CONTRACT, "version": 1},
    "renewMaintenanceContract": {**CONTRACT, "starts_on": "2027-07-01", "ends_on": "2028-06-30"},
    "closeMaintenanceContract": REASON,
    "checkMeetingNotice": {"kind": "annual", "on": "2027-03-01"},
    "createNotice": NOTICE,
    "updateNotice": {**NOTICE, "version": 1},
    "countNoticeAudience": NOTICE["audience"],
    "publishNotice": {"version": 1},
    "returnNotice": REASON,
    "withdrawNotice": REASON,
    "sendEmergencyNotice": {
        "title": "Gas leak",
        "body": "Leave the building.",
        "audience": NOTICE["audience"],
        "confirmed": {"with_login": 1, "without_login": 0},
    },
    "raiseComplaint": {**COMPLAINT, "unit_id": str(uuid.uuid7())},
    "recordComplaint": {**COMPLAINT, "place": "society"},
    "commentOnComplaint": {"text": "It got worse"},
    "confirmComplaint": {"rating": 5},
    "reopenComplaint": REASON,
    "withdrawComplaint": {},
    "startComplaintWork": {},
    "holdComplaint": {**REASON, "until": "2027-01-20"},
    "resolveComplaint": PUT_RIGHT[1],
    "addComplaintNote": {"text": "The third time"},
    "updateComplaint": {"version": 1, "category": "water", "priority": "urgent"},
    "assignComplaint": GIVEN[1],
    "closeComplaint": REASON,
    "saveComplaintRule": {
        "category": "lift",
        "version": None,
        "normal_hours": 24,
        "urgent_hours": 4,
    },
    "startUpload": {"file_name": "a.pdf", "content_type": "application/pdf", "size": 5},
    "createDocument": {**DOCUMENT, "file_id": SOMEBODY},
    "updateDocument": {**DOCUMENT, "version": 1},
    "addDocumentVersion": {"version": 1, "file_id": SOMEBODY},
    "withdrawDocument": REASON,
    "createDocumentLink": {},
    "recordVisit": {"kind": "guest", "visitor_name": "Ravi"},
    "moveVisit": {"to": "gone"},
    "answerVisit": {"answer": "let_in"},
    "checkPassCode": {"code": "123456"},
    "enterOnPass": {"people_count": 1},
    "reportIncident": {"kind": "other", "description": "The barrier is stuck"},
    "createVisitorPass": {
        "visitor_name": "Ravi",
        "valid_from": "2027-01-15T10:00:00Z",
        "valid_until": "2027-01-15T18:00:00Z",
    },
    "saveDeliveryChoice": {"choice": "let_in"},
    "saveGateRule": {"no_answer": "supervisor", "answer_minutes": 5},
    "createGate": {"name": "Main gate"},
    "helperComesIn": {},
    "helperLeaves": {},
    "checkHelperNumber": {"number": "12345"},
    "addMyHelper": {"name": "Sunita", "kind": "maid"},
    "joinHelper": {"number": "12345"},
    "answerHelperProposal": {"works_here": True},
    "saveHelperMessages": {"tell": False},
    "createHelper": {"name": "Sunita", "kind": "maid"},
    "updateHelper": {"version": 1, "name": "Sunita", "kind": "cook"},
    "endHelper": REASON,
    "addHelperFlat": {"unit_id": str(uuid.uuid7())},
    "updateGate": {"version": 1, "name": "Back gate", "in_use": True},
    "closeIncident": {"outcome": "Repaired"},
    "readMyNotifications": {"up_to": SOMEBODY},
    "saveMyAlertChoice": {"category": "community", "push": False},
    "addBillingPolicy": {
        "starts_on": "2028-04-01",
        "months": 1,
        "due_days": 9,
        "grace_days": 0,
        "interest_percent": "12",
        "decision": "meeting",
    },
    "addChargeHead": CHARGE,
    "updateChargeHead": {**CHARGE, "version": 1},
    "addChargePrice": PRICE,
    "previewCharge": PRICE,
    "saveReadings": {
        "starts_on": "2028-04-01",
        "readings": [{"unit_id": str(uuid.uuid7()), "quantity": "1"}],
    },
    "prepareBillRun": {"starts_on": "2026-04-01", "bill_date": "2026-04-01"},
    "changeBillRun": {"version": 1, "bill_date": "2026-04-01"},
    "rejectBillRun": REASON,
    "prepareAdjustment": ADJUSTMENT,
    "rejectAdjustment": REASON,
    "recordPayment": {
        "method": "cash",
        "amount": "10",
        "received_on": "2026-04-01",
        "shares": [],
    },
    "matchPayment": {"shares": [{"account_id": SOMEBODY, "amount": "10"}]},
    "clearCheque": {"on": "2026-04-01", "bank_account_id": SOMEBODY},
    "bounceCheque": {"on": "2026-04-01", "reason": "funds insufficient"},
    "requestPaymentCancel": REASON,
    "refusePaymentCancel": REASON,
    "declineAdjustment": REASON,
    "saveOpeningBalance": {"version": 0, "lines": [], "dues": [], "advances": []},
    "rejectOpeningBalance": REASON,
    "exportBooks": {"start": "2026-04-01", "end": "2026-06-30"},
    "startBooks": {"chart": "cooperative", "from_month": "2026-04-01"},
    "requestPeriodClose": REASON,
    "requestPeriodReopen": REASON,
    "approveCloseRequest": REASON,
    "rejectCloseRequest": REASON,
    "createAccount": {"code": "4990", "name": "Scrap sales", "type": "income"},
    "updateAccount": {"version": 1, "name": "Hall", "parent_id": None, "active": True},
    "createFund": {**FUND, "account_code": "3990"},
    "updateFund": {
        **FUND,
        "version": 1,
        "restricted": True,
        "treatment": "direct",
        "active": True,
    },
    "createDeposit": DEPOSIT,
    "updateDeposit": {**DEPOSIT, "version": 1},
    "previewVoucher": VOUCHER,
    "createVoucher": VOUCHER,
    "updateVoucher": {**VOUCHER, "version": 1},
    "rejectVoucher": REASON,
    "reverseJournalEntry": {"entry_date": "2027-03-31", **REASON},
    "createTenantApplication": APPLICATION,
    "updateTenantApplication": {**APPLICATION, "version": 1},
    "confirmTenantApplication": {"document": "letter of 1 January"},
    "withdrawTenantApplication": REASON,
    "askTenantApplication": REASON,
    "recordTenantCheck": {"kind": "police", "state": "done"},
    "approveTenantApplication": REASON,
    "rejectTenantApplication": REASON,
    "recordMoveIn": {"on": "2027-02-01"},
    "recordNoShow": REASON,
    "createCommitteeTerm": {"starts_on": "2027-01-01", "basis": "election"},
    "updateCommitteeTerm": {"version": 1, "starts_on": "1999-01-01", "basis": "election"},
    "proposeOfficeHolder": {
        "term_id": str(uuid.uuid7()),
        "party_id": str(uuid.uuid7()),
        "office": "treasurer",
        "since": "2027-01-01",
        **REASON,
    },
    "approveOfficeHolder": REASON,
    "rejectOfficeHolder": REASON,
    "endOfficeHolding": REASON,
    "transferOwnership": OWNERSHIP,
    "correctOwnership": {**OWNERSHIP, **REASON},
    "startOccupancy": {"kind": "let", "primary_party_id": SOMEBODY, "since": "2026-01-01"},
    "endOccupancy": ENDS,
    "saveLease": {"starts": "2027-01-01", "ends": "2027-12-01"},
    "addOccupant": {"display_name": "Ravi", "relationship": "parent"},
    "countChildren": {"children_count": 2},
    "addVehicle": {"kind": "car", "registration_number": "MH12AB1234"},
    "giveUnitPower": {"party_id": SOMEBODY, "power": "manage_vehicles"},
    "admitMember": {"party_id": SOMEBODY, "member_class": "member", "register_number": "1"},
    "endMember": ENDS,
    "issueCertificate": {"number": "NEW-NUMBER", "shares": 10, "holders": [SOMEBODY]},
    "endCertificate": {**ENDS, "ended_as": "transferred"},
    "confirmRegister": {"part": "owners"},
    "createParkingSlots": {"items": [{"label": "P-1"}]},
    "allotParkingSlot": {"unit_id": str(uuid.uuid7()), "since": "2027-01-01"},
    "releaseParkingSlot": ENDS,
    "importRegister": {
        "dry_run": True,
        "rows": [{"flat": "A-101", "part": "owner", "name": "Asha"}],
    },
    "removeUnit": REASON,
    "createParty": {
        "display_name": "Asha",
        "contacts": [{"kind": "phone", "value": "9000000001"}],
    },
    "updateParty": {"version": 1, "kind": "person", "display_name": "Asha K"},
    "addContactPoint": {"kind": "email", "value": "asha@example.com"},
    "recordIdentityDocument": {"kind": "pan", "last_four": "234f"},
    "shareContactPoint": {"visibility": "committee"},
    "proposeRepresentation": {
        "representative_id": str(uuid.uuid7()),
        "represented_id": str(uuid.uuid7()),
        "basis": "guardian",
        "powers": ["manage_household"],
        "document": "court order",
        "valid_from": "2027-01-01",
    },
    "approveRepresentation": REASON,
    "rejectRepresentation": REASON,
    "endRepresentation": REASON,
    "createInvitation": {
        "display_name": "Asha",
        "contact_kind": "phone",
        "contact": "9000000001",
    },
    "proposeRoleAssignment": {
        "membership_id": str(uuid.uuid7()),
        "role": "security_guard",
        **REASON,
    },
    "saveSocietyProfile": {"legal_name": "Green Park Society"},
    "createStructureNode": {"kind": "tower", "name": "Tower A"},
    "updateStructureNode": {
        "version": 1,
        "name": "Tower B",
        "parent_id": None,
        "has_lift": True,
    },
    "createUnits": {"items": [{"label": "A-101"}]},
    "updateUnit": {
        "version": 1,
        "label": "A-102",
        "kind": "flat",
        "node_id": None,
        "floor_label": None,
        "construction_cost": None,
    },
    "measureUnit": {
        "kind": "carpet",
        "value": "650.5",
        "source": "agreement",
        "valid_from": "2027-01-01",
    },
    "mergeParty": {"into": str(uuid.uuid7()), **REASON},
    "endMembership": REASON,
    "approveRoleAssignment": REASON,
    "rejectRoleAssignment": REASON,
    "endRoleAssignment": REASON,
}


class AnyId(dict[str, uuid.UUID]):
    """Fills every id in a path that was not given."""

    def __missing__(self, _: str) -> uuid.UUID:
        return uuid.uuid7()


def add_recent_second_factor(database: Database, user: uuid.UUID) -> None:
    """The session that the fake access gives to everybody."""
    now = FakeClock().now()
    with database.transaction() as session:
        session.add(
            UserAccount(
                id=user,
                status="active",
                phone_hash=str(user),
                phone_encrypted="x",
                created_at=now,
                updated_at=now,
            )
        )
        session.flush()
        session.add(
            UserSession(
                id=session_id_of(user),
                user_account_id=user,
                client="mobile",
                created_at=now,
                second_factor_at=now,
                last_used_at=now,
                expires_at=now + timedelta(days=1),
            )
        )


def register_society(database: Database, society: uuid.UUID) -> None:
    """Rules that depend on the state and the kind of society need this."""
    now = FakeClock().now()
    with database.transaction() as session:
        session.add(
            SocietyRegistration(
                society_id=society,
                name="Green Park",
                organisation_type="cooperative_housing_society",
                state_code="MH",
                status="active",
                version=1,
                creation_key=str(society),
                created_at=now,
                updated_at=now,
            )
        )


def test_every_operation_declares_a_permission(api: FastAPI) -> None:
    routes = [
        route
        for route in iter_route_contexts(api.routes)
        if (route.path or "").startswith("/api/v1/societies/")
    ]
    assert len(routes) == len(list(operations(api))) > 0
    for route in routes:
        assert isinstance(route.original_route, StrictRoute), route.path
        permission = declared_permission(route.dependant)
        assert permission is not None, f"{route.path} declares no permission"
        assert len(permission.split(".")) == 3
        assert permission in PERMISSIONS


def test_every_operation_refuses_strangers_and_unknown_parameters(
    api: FastAPI, client: TestClient, society_a: uuid.UUID, society_b: uuid.UUID
) -> None:
    for method, path, _ in operations(api):
        own, other = (path.format_map(AnyId(society_id=s)) for s in (society_a, society_b))
        headers = {"Idempotency-Key": "key-00000001"}

        no_token = client.request(method, own, headers={**headers, "Authorization": ""})
        assert_problem(no_token, 401, "auth.not_signed_in")
        bad_token = client.request(method, own, headers={**headers, "Authorization": "Bearer x"})
        assert_problem(bad_token, 401, "auth.not_signed_in")

        not_mine = assert_problem(
            client.request(method, other, headers=headers), 404, "resource.not_found"
        )
        missing = path.format_map(AnyId())
        unknown = assert_problem(
            client.request(method, missing, headers=headers), 404, "resource.not_found"
        )
        # A society that exists must look exactly like one that does not.
        assert {**not_mine, "request_id": ""} == {**unknown, "request_id": ""}

        extra = client.request(method, own, params={"society_id": str(society_b)}, headers=headers)
        body = assert_problem(extra, 422, "request.invalid")
        assert body["errors"][0]["field"] == "query.society_id"


def test_every_operation_hides_objects_of_other_societies(
    api: FastAPI,
    client: TestClient,
    app_db: Database,
    databases: dict[str, Database],
    society_a: uuid.UUID,
    society_b: uuid.UUID,
) -> None:
    for user, society in ((USER, society_a), (STRANGER, society_b)):
        add_member(app_db, society, user, "society_admin", "secretary")
        add_recent_second_factor(databases["identity"], user)
        register_society(databases["platform"], society)
        in_books(a_fund)(client, society, app_db)
    stranger = TestClient(api, headers={"Authorization": f"Bearer {STRANGER}"})
    for method, path, operation in operations(api):
        own_ids = [p["name"] for p in operation["parameters"] if p["in"] == "path"]
        if own_ids == ["society_id"]:
            continue
        name = operation["operationId"]
        (id_name,) = set(own_ids) - {"society_id"}
        ids = {id_name: OBJECT_FACTORIES[name](stranger, society_b, app_db)}
        body = BODIES.get(name)
        if name in SECOND_OBJECT:
            field, factory = SECOND_OBJECT[name]
            body = {**(body or {}), field: str(factory(stranger, society_b, app_db))}
        if body and SOMEBODY in json.dumps(body):
            person = a_party(stranger, society_b, app_db)
            if name == "giveUnitPower":
                with app_db.society_transaction(context_for(society_b), FakeAccess()) as uow:
                    home = select(Occupancy.primary_party_id).where(Occupancy.id == ids[id_name])
                    person = uow.session.scalar(home)
            body = about(name, person)
        if name in ("createBankMatches", "proposeLineVouchers"):
            with app_db.society_transaction(context_for(society_b), FakeAccess()) as uow:
                of_account = StatementLine.bank_account_id == ids[id_name]
                lines = [
                    str(one)
                    for one in uow.session.scalars(select(StatementLine.id).where(of_account))
                ]
            income = str(in_books(an_account("4120"))(stranger, society_b, app_db))
            body = (
                {"matches": [{"line_ids": lines}]}
                if name == "createBankMatches"
                else {"line_ids": lines, "account_id": income, "narration": "Interest"}
            )
        if name == "clearChequeFromLine":
            cheque = a_payment("cheque")(stranger, society_b, app_db)
            body = {"payment_id": str(cheque)}
        if name == "matchPayment":
            account = str(a_receivable_account(stranger, society_b, app_db))
            body = {"shares": [{"account_id": account, "amount": "10"}]}
        if name in ("clearCheque", "bounceCheque"):
            with app_db.society_transaction(context_for(society_b), FakeAccess()) as uow:
                body = {**(body or {}), "on": str(uow.session.scalar(LATEST_OPEN_DAY))}
        if name in ("requestVendorBillCancel", "requestVendorPaymentCancel", "recordVendorPaid"):
            with app_db.society_transaction(context_for(society_b), FakeAccess()) as uow:
                field = "paid_on" if name == "recordVendorPaid" else "on"
                body = {**(body or {}), field: str(uow.session.scalar(LATEST_OPEN_DAY))}
        if name == "updateVendorBill":
            with app_db.society_transaction(context_for(society_b), FakeAccess()) as uow:
                bill = get_row(uow, VendorInvoice, ids[id_name])
                body = {**(body or {}), "vendor_id": str(bill.vendor_id)}
        if name == "updateDeposit":
            fund = in_books(a_general_fund)(stranger, society_b, app_db)
            body = {**(body or {}), "fund_id": str(fund)}
        if name == "updateChargeHead":
            fund = in_books(a_general_fund)(stranger, society_b, app_db)
            income = in_books(an_account("4010"))(stranger, society_b, app_db)
            body = {**(body or {}), "fund_id": str(fund), "income_account_id": str(income)}
        if name == "saveReadings":
            unit = a_unit(stranger, society_b, app_db)
            body = {**(body or {}), "readings": [{"unit_id": unit, "quantity": "1"}]}
        if name == "reverseJournalEntry":
            with app_db.society_transaction(context_for(society_b), FakeAccess()) as uow:
                body = {**REASON, "entry_date": str(uow.session.scalar(LATEST_OPEN_DAY))}
        query = {
            p["name"]: DAYS[p["name"]]
            for p in operation["parameters"]
            if p["in"] == "query" and p["required"]
        }
        # The person who may not see it is tried first, before the object is used up.
        own, other = (path.format(society_id=one, **ids) for one in (society_a, society_b))
        once = {"Idempotency-Key": f"key-{name}"}
        hidden = client.request(method, own, json=body, params=query, headers=once)
        visible = stranger.request(method, other, json=body, params=query, headers=once)
        assert visible.is_success, (name, visible.text)
        assert_problem(hidden, 404, "resource.not_found")


def test_every_operation_checks_its_permission(
    api: FastAPI, client: TestClient, access: FakeAccess, society_a: uuid.UUID
) -> None:
    access.denied = {
        declared_permission(route.dependant) or ""
        for route in iter_route_contexts(api.routes)
        if (route.path or "").startswith("/api/v1/societies/")
    }
    for method, path, operation in operations(api):
        needed = [
            p["name"] for p in operation["parameters"] if p["in"] == "query" and p["required"]
        ]
        response = client.request(
            method,
            path.format_map(AnyId(society_id=society_a)),
            params={name: DAYS.get(name) or str(uuid.uuid4()) for name in needed},
            json=BODIES.get(operation["operationId"]),
            headers={"Idempotency-Key": "key-00000001"},
        )
        assert_problem(response, 403, "access.denied")


def test_the_shipped_default_refuses_everybody(
    services: ApiServices,
    identity: IdentityHttp,
    access_http: AccessHttp,
    client: TestClient,
    society_a: uuid.UUID,
) -> None:
    deny = DenyAll()
    closed = replace(services, authenticator=deny, access=deny)
    locked = TestClient(create_app(closed, identity, access_http))
    response = locked.get(
        f"{base(society_a)}/audit-records", headers={"Authorization": f"Bearer {USER}"}
    )
    assert_problem(response, 401, "auth.not_signed_in")


def test_a_forgotten_permission_check_rolls_the_change_back(
    api: FastAPI, client: TestClient, app_db: Database, clock: FakeClock, society_a: uuid.UUID
) -> None:
    @api.post("/api/v1/societies/{society_id}/careless")
    def careless(uow: Annotated[Any, in_society("test.thing.create")]) -> dict[str, str]:
        record_audit(uow, clock, action="a", object_type="o", object_id=uuid.uuid7())
        uow.session.flush()
        return {"result": "looks fine"}

    response = TestClient(api, raise_server_exceptions=False).post(
        f"{base(society_a)}/careless", headers=client.headers
    )
    assert_problem(response, 500, "service.error")
    assert count(app_db, society_a, AuditRecord) == 0


def test_a_failure_at_commit_is_reported(
    api: FastAPI, client: TestClient, society_a: uuid.UUID, clock: FakeClock
) -> None:
    @api.post("/api/v1/societies/{society_id}/late-failure")
    def late(uow: Annotated[Any, in_society("test.thing.create")]) -> dict[str, str]:
        uow.authorise("test.thing.create")
        # Not flushed here, so the missing columns are refused only when the request commits.
        uow.session.add(Job(id=uuid.uuid7(), society_id=society_a))
        return {"result": "looks fine"}

    response = client.post(f"{base(society_a)}/late-failure")
    assert_problem(response, 500, "service.error")


# The sample operations


def test_a_check_is_started_audited_and_queued(
    client: TestClient, app_db: Database, society_a: uuid.UUID
) -> None:
    response = start_check(client, society_a)
    assert response.status_code == 202
    job = response.json()
    assert (job["status"], job["type"]) == ("queued", "system.check")
    assert client.get(f"{base(society_a)}/jobs/{job['id']}").json() == job

    records = client.get(f"{base(society_a)}/audit-records").json()["items"]
    assert [(r["action"], r["object_id"], r["actor_user_id"]) for r in records] == [
        ("system.check.requested", job["id"], str(USER))
    ]
    assert records[0]["request_id"] == response.headers["x-request-id"]
    assert count(app_db, society_a, OutboxDispatch) == 1


def test_a_repeated_command_returns_the_first_result(
    client: TestClient, app_db: Database, clock: FakeClock, society_a: uuid.UUID
) -> None:
    first = start_check(client, society_a)
    clock.advance(timedelta(hours=1))
    assert start_check(client, society_a).json() == first.json()
    assert start_check(client, society_a, "another-key").json()["id"] != first.json()["id"]
    assert count(app_db, society_a, Job) == 2
    clock.advance(timedelta(hours=24))
    assert start_check(client, society_a).json()["id"] != first.json()["id"]


def test_simultaneous_repeats_act_once(
    client: TestClient, app_db: Database, society_a: uuid.UUID
) -> None:
    with ThreadPoolExecutor(8) as threads:
        responses = list(threads.map(lambda _: start_check(client, society_a), range(16)))
    assert {r.status_code for r in responses} == {202}
    assert len({r.json()["id"] for r in responses}) == 1
    assert count(app_db, society_a, Job) == 1


def test_a_key_cannot_be_reused_for_another_request(
    api: FastAPI, client: TestClient, app_db: Database, access: FakeAccess, society_a: uuid.UUID
) -> None:
    from app.core.idempotency import IdempotencyKeyReused, run_once
    from app.modules.audit.api.routes import AuditChange

    def attempt(fingerprint: str) -> None:
        with app_db.society_transaction(context_for(society_a, USER), access) as uow:
            run_once(
                uow,
                key="key-00000001",
                request_fingerprint=fingerprint,
                response_model=AuditChange,
                command=lambda: AuditChange(old=None, new=None),
                clock=FakeClock(),
            )

    attempt("first body")
    with pytest.raises(IdempotencyKeyReused):
        attempt("second body")


def test_a_command_needs_an_idempotency_key(client: TestClient, society_a: uuid.UUID) -> None:
    body = assert_problem(client.post(f"{base(society_a)}/system-checks"), 422, "request.invalid")
    assert body["errors"][0]["field"] == "header.idempotency-key"


def test_audit_records_are_paged_and_filtered(
    client: TestClient, app_db: Database, clock: FakeClock, society_a: uuid.UUID
) -> None:
    target = uuid.uuid7()
    with app_db.society_transaction(context_for(society_a), FakeAccess()) as uow:
        for number in range(5):
            record_audit(
                uow,
                clock,
                action=f"n{number}",
                object_type="thing",
                object_id=target if number == 3 else uuid.uuid7(),
                changes={
                    "label": Change("A-1", "A-2"),
                    "phone": Change("9876543210", None, sensitive=True),
                },
            )
            uow.session.flush()
    url, seen, cursor = f"{base(society_a)}/audit-records", [], None
    while True:
        page = client.get(url, params={"limit": 2, **({"cursor": cursor} if cursor else {})})
        seen += [item["action"] for item in page.json()["items"]]
        cursor = page.json()["next_cursor"]
        if cursor is None:
            break
    assert seen == ["n4", "n3", "n2", "n1", "n0"]

    (only,) = client.get(url, params={"object_id": str(target)}).json()["items"]
    assert only["changes"] == {
        "label": {"old": "A-1", "new": "A-2"},
        "phone": {"old": "***", "new": None},
    }
    assert_problem(client.get(url, params={"limit": 101}), 422, "request.invalid")
    assert_problem(client.get(url, params={"cursor": "nonsense!"}), 422, "request.invalid")


# Envelope


def test_request_ids_are_kept_or_created(client: TestClient) -> None:
    kept = client.get("/health/live", headers={"X-Request-ID": "abc-12345"})
    assert kept.headers["x-request-id"] == "abc-12345"
    for bad in ("short", "x" * 65, 'inject"ed-value'):
        created = client.get("/health/live", headers={"X-Request-ID": bad})
        assert uuid.UUID(created.headers["x-request-id"])


def test_unknown_addresses_and_methods_use_the_problem_format(client: TestClient) -> None:
    assert_problem(client.get("/nowhere"), 404, "resource.not_found")
    assert_problem(client.delete("/health/live"), 405, "request.method")


def test_health(client: TestClient) -> None:
    assert client.get("/health/live").status_code == 204
    assert client.get("/health/ready").status_code == 204


def test_an_unreachable_database_gives_503(
    services: ApiServices, identity: IdentityHttp, access_http: AccessHttp
) -> None:
    broken = Database("postgresql+psycopg://app:x@127.0.0.1:1/none", process="test-broken")
    client = TestClient(create_app(replace(services, database=broken), identity, access_http))
    assert_problem(client.get("/health/ready"), 503, "service.unavailable")


def test_the_access_log_names_the_route_and_society_but_not_the_address(
    client: TestClient, society_a: uuid.UUID, capsys: pytest.CaptureFixture[str]
) -> None:
    from app.core.logging import configure_logging

    configure_logging("INFO")
    job_id = uuid.uuid7()
    client.get(f"{base(society_a)}/jobs/{job_id}")
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    (line,) = [line for line in lines if line["event"] == "request"]
    assert line["route"] == "/api/v1/societies/{society_id}/jobs/{job_id}"
    assert (line["society_id"], line["user_id"]) == (str(society_a), str(USER))
    assert str(job_id) not in json.dumps(line)
