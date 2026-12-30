"""What each database role can reach, tried with direct SQL and no help from the application."""

import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import Table, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.exc import DBAPIError, ProgrammingError
from sqlalchemy.orm import Session

import app.entrypoints.composition  # noqa: F401
from app.core.database import (
    Base,
    Database,
    DataClass,
    SocietyAlreadySet,
    UnsafeDatabaseRole,
    enter_society,
    enter_user,
)
from app.core.tables import OutboxDispatch, OutboxEvent
from tests.conftest import FakeAccess, FakeClock, context_for

SOCIETY_TABLES = [
    table
    for table in Base.metadata.sorted_tables
    if table.info["data_class"] in (DataClass.SOCIETY, DataClass.BRIDGE)
]
USER_TABLES = [
    table for table in Base.metadata.sorted_tables if table.info["data_class"] is DataClass.USER
]
ALL_TABLES = Base.metadata.sorted_tables


def names(tables: list[Table]) -> list[str]:
    return [table.fullname for table in tables]


def sample_rows(society_id: uuid.UUID, clock: FakeClock) -> dict[str, Any]:
    """A valid row, or a list of them, for every society table. A new table needs an entry."""
    now, event_id, membership_id = clock.now(), uuid.uuid7(), uuid.uuid7()
    node_id, unit_id = uuid.uuid7(), uuid.uuid7()
    party_id, other_party = uuid.uuid7(), uuid.uuid7()
    tenure_id, occupancy_id, slot_id, certificate_id = (uuid.uuid7() for _ in range(4))

    term_id, application_id = uuid.uuid7(), uuid.uuid7()
    file_id, document_id = uuid.uuid7(), uuid.uuid7()
    complaint_id, complaint_event = uuid.uuid7(), uuid.uuid7()
    year_id, period_id, snapshot_id, entry_id = (uuid.uuid7() for _ in range(4))
    bank_id, surplus_id, fund_id = (uuid.uuid7() for _ in range(3))
    account_id, item_id = uuid.uuid7(), uuid.uuid7()
    component_id, advance_id, credit_id, policy_id = (uuid.uuid7() for _ in range(4))
    head_id, run_id, invoice_id, note_id = (uuid.uuid7() for _ in range(4))
    message_id, vendor_id, vendor_item_id, notice_id = (uuid.uuid7() for _ in range(4))
    gate_id, pass_id, helper_id, rule_id = (uuid.uuid7() for _ in range(4))
    payment_id, first = uuid.uuid7(), date(2027, 1, 1)
    bank_account_id, statement_id, statement_line_id = (uuid.uuid7() for _ in range(3))
    journal_line_id, voucher_id, match_id = (uuid.uuid7() for _ in range(3))
    # Of a bill or a note.
    numbered = {
        "society_id": society_id, "year_id": year_id, "serial": 1, "number": "1", "line_count": 1,
        "total": 5, "entry_id": entry_id, "created_at": now,
    }  # fmt: skip
    line = {
        "id": uuid.uuid7(), "society_id": society_id, "position": 1, "kind": "charge",
        "name": "Water", "component_id": component_id, "fund_id": fund_id, "account_id": bank_id,
        "amount": 5,
    }  # fmt: skip
    of_january = {"starts_on": date(2027, 1, 1), "ends_on": date(2027, 1, 31)}

    def dated(**values: Any) -> dict[str, Any]:
        return {
            "id": uuid.uuid7(), "society_id": society_id, "created_at": now,
            "period": Range(date(2027, 1, 1), None), **values,
        }  # fmt: skip

    edited = {"society_id": society_id, "version": 1, "created_at": now, "updated_at": now}
    return {
        "core.outbox_event": {
            "id": event_id, "society_id": society_id, "type": "t", "payload": {},
            "request_id": "r", "created_at": now,
        },
        "core.processed_event": {
            "society_id": society_id, "event_id": event_id, "consumer": "c", "processed_at": now,
        },
        "core.idempotency_key": {
            "id": uuid.uuid7(), "society_id": society_id, "actor_user_id": uuid.uuid7(),
            "key": "k", "request_fingerprint": "f", "created_at": now, "expires_at": now,
        },
        "core.job": {
            "id": uuid.uuid7(), "society_id": society_id, "type": "t", "parameters": {},
            "status": "queued", "created_at": now,
        },
        "access.society_membership": {
            "id": membership_id, "society_id": society_id, "user_account_id": uuid.uuid7(),
            "display_name": "n", "started_at": now,
        },
        "access.invitation": {
            "id": uuid.uuid7(), "society_id": society_id, "display_name": "n",
            "contact_kind": "phone", "contact_hash": "h", "contact_encrypted": "e",
            "founding": False, "status": "pending", "created_at": now, "expires_at": now,
        },
        "access.role_assignment": {
            "id": uuid.uuid7(), "society_id": society_id, "membership_id": membership_id,
            "role": "accountant", "status": "active", "reason": "r", "proposed_at": now,
        },
        "society.society": {
            **edited, "id": uuid.uuid7(), "legal_name": "n", "financial_year_start_month": 4,
            "jurisdiction_key": "general", "jurisdiction_version": 1,
        },
        "society.structure_node": {
            **edited, "id": node_id, "kind": "tower", "name": "A", "sort_key": "a",
            "has_lift": False,
        },
        "society.unit": {
            **edited, "id": unit_id, "node_id": node_id, "kind": "flat", "label": "A-1",
            "sort_key": "a-1",
        },
        "society.unit_measurement": {
            "id": uuid.uuid7(), "society_id": society_id, "unit_id": unit_id, "kind": "carpet",
            "value": 500, "source": "s", "period": Range(date(2027, 1, 1), None),
            "created_at": now,
        },
        "people.party": [
            {**edited, "id": one, "kind": "person", "display_name": "n", "sort_key": "n"}
            for one in (party_id, other_party)
        ],
        "people.contact_point": {
            "id": uuid.uuid7(), "society_id": society_id, "party_id": party_id, "kind": "phone",
            "value_hash": "h", "value_encrypted": "e", "visibility": "private", "created_at": now,
        },
        "people.consent_record": {
            "id": uuid.uuid7(), "society_id": society_id, "user_account_id": uuid.uuid7(),
            "purpose": "privacy_notice", "decision": "seen", "wording_version": 1, "at": now,
        },
        "privacy.deletion_rule": {
            "id": rule_id, "society_id": society_id, "kind": "visitors", "days": 365,
            "advice": "a", "status": "proposed", "proposed_at": now, "proposed_by": uuid.uuid7(),
        },
        "privacy.deletion_run": {
            "id": uuid.uuid7(), "society_id": society_id, "rule_id": rule_id, "kind": "visitors",
            "on_day": first, "older_than": now, "removed": 1, "finished_at": now,
        },
        "people.identity_document_ref": {
            "id": uuid.uuid7(), "society_id": society_id, "party_id": party_id, "kind": "pan",
            "last_four": "234F", "verified_at": now,
        },
        "people.representation": {
            "id": uuid.uuid7(), "society_id": society_id, "representative_id": party_id,
            "represented_id": other_party, "basis": "guardian", "powers": ["manage_household"],
            "document": "d", "period": Range(date(2027, 1, 1), None), "status": "proposed",
            "proposed_at": now,
        },
        "property.ownership_tenure": dated(
            id=tenure_id, unit_id=unit_id, basis="resale", shares_stated=False,
            primary_party_id=party_id,
        ),
        "property.ownership_share": {
            "id": uuid.uuid7(), "society_id": society_id, "tenure_id": tenure_id,
            "party_id": party_id, "position": 1,
        },
        "property.member_record": dated(
            unit_id=unit_id, party_id=party_id, holder_order=1, register_number="1", sort_key="1",
            **{"class": "member"},
        ),
        "property.share_certificate": dated(
            id=certificate_id, unit_id=unit_id, number="1", shares=10
        ),
        "property.share_certificate_holder": {
            "id": uuid.uuid7(), "society_id": society_id, "certificate_id": certificate_id,
            "party_id": party_id, "position": 1,
        },
        "property.occupancy": dated(
            id=occupancy_id, unit_id=unit_id, kind="let", household=1, primary_party_id=party_id,
            children_count=0,
        ),
        "property.occupant": dated(
            occupancy_id=occupancy_id, party_id=party_id, relationship="primary"
        ),
        "property.lease": {
            **edited, "id": uuid.uuid7(), "occupancy_id": occupancy_id,
            "term": Range(date(2027, 1, 1), date(2027, 12, 1)), "police_check": "not_started",
        },
        "property.unit_delegation": dated(
            occupancy_id=occupancy_id, party_id=party_id, power="manage_vehicles"
        ),
        "property.vehicle": dated(
            occupancy_id=occupancy_id, kind="car", registration_number="MH12AB1234"
        ),
        "property.parking_slot": {
            **edited, "id": slot_id, "label": "P1", "sort_key": "p1", "kind": "open",
        },
        "property.parking_allotment": dated(slot_id=slot_id, unit_id=unit_id),
        "property.register_confirmation": {
            "id": uuid.uuid7(), "society_id": society_id, "part": "owners", "records": 1,
            "confirmed_at": now,
        },
        "committee.term": {
            **edited, "id": term_id, "starts_on": date(2027, 1, 1), "basis": "election",
        },
        "committee.office_holding": dated(
            term_id=term_id, party_id=party_id, office="chairman", kind="elected",
            status="approved", reason="r",
        ),
        "documents.stored_file": {
            "id": file_id, "society_id": society_id, "file_name": "a.pdf",
            "content_type": "application/pdf", "size": 5, "status": "pending", "created_at": now,
        },
        "documents.document": {
            **edited, "id": document_id, "title": "Bye-laws", "category": "bye_laws",
            "audience": "everyone", "latest": 1,
        },
        "documents.document_version": {
            "id": uuid.uuid7(), "society_id": society_id, "document_id": document_id,
            "number": 1, "file_id": file_id, "created_at": now,
        },
        "complaints.category_rule": {
            **edited, "id": uuid.uuid7(), "category": "lift", "normal_hours": 24,
            "urgent_hours": 4,
        },
        "complaints.complaint": {
            **edited, "id": complaint_id, "year": 2027, "serial": 1, "title": "The tap drips",
            "category": "plumbing", "priority": "normal", "place": "home", "unit_id": unit_id,
            "node_id": node_id, "occupancy_id": occupancy_id, "tenure_id": tenure_id,
            "by_office": False, "status": "open", "counted_from": now, "due_at": now,
        },
        "complaints.complaint_event": {
            "id": complaint_event, "society_id": society_id, "complaint_id": complaint_id,
            "kind": "raised", "internal": False, "created_at": now,
        },
        "complaints.complaint_photo": {
            "id": uuid.uuid7(), "society_id": society_id, "event_id": complaint_event,
            "file_id": file_id,
        },
        "residency.application": {
            **edited, "id": application_id, "unit_id": unit_id, "tenure_id": tenure_id,
            "kind": "let", "status": "draft", "starts_on": date(2027, 1, 1),
            "ends_on": date(2027, 12, 1), "children_count": 0, "people": [{"name": "n"}],
        },
        "residency.verification_check": {
            "id": uuid.uuid7(), "society_id": society_id, "application_id": application_id,
            "kind": "police", "state": "pending", "updated_at": now,
        },
        "residency.application_step": {
            "id": uuid.uuid7(), "society_id": society_id, "application_id": application_id,
            "status": "draft", "at": now,
        },
        "accounting.financial_year": {
            "id": year_id, "society_id": society_id, "label": "2026-27", "status": "open",
            "starts_on": date(2026, 4, 1), "ends_on": date(2027, 3, 31), "created_at": now,
        },
        "accounting.period": {
            "id": period_id, "society_id": society_id, "year_id": year_id, "number": 10,
            "kind": "month", "status": "open", **of_january,
        },
        "accounting.account": [
            {
                **edited, "id": one, "code": code, "name": "n", "type": type_, "heading": False,
                "active": True,
            }
            for one, code, type_ in ((bank_id, "1", "asset"), (surplus_id, "3", "equity"))
        ],
        "accounting.fund": {
            **edited, "id": fund_id, "name": "n", "purpose": "p", "general": True,
            "restricted": False, "treatment": "through_statement", "active": True,
            "balance_account_id": surplus_id,
        },
        "accounting.investment": {
            **edited, "id": uuid.uuid7(), "fund_id": fund_id, "account_id": bank_id, "bank": "b",
            "reference": "r", "principal": 1, "rate": 7, "interest": "paid_out",
            "starts_on": date(2027, 1, 1), "matures_on": date(2028, 1, 1),
        },
        "accounting.number_series": {
            "id": uuid.uuid7(), "society_id": society_id, "year_id": year_id, "kind": "journal",
            "last_number": 1,
        },
        "accounting.journal_entry": {
            "id": entry_id, "society_id": society_id, "year_id": year_id, "period_id": period_id,
            "serial": 1, "number": "1", "entry_type": "ordinary", "entry_date": date(2027, 1, 5),
            "narration": "n", "source_type": "s", "source_id": uuid.uuid7(), "posting_key": "k",
            "fingerprint": "f", "line_count": 2, "total": 10, "prepared_by": uuid.uuid7(),
            "posted_at": now,
        },
        "accounting.journal_line": [
            {
                "id": line_id, "society_id": society_id, "entry_id": entry_id,
                "entry_date": date(2027, 1, 5), "position": position, "account_id": account,
                "fund_id": fund_id, "debit": debit, "credit": 10 - debit,
            }
            for line_id, position, account, debit in (
                (journal_line_id, 1, bank_id, 10), (uuid.uuid7(), 2, surplus_id, 0),
            )
        ],
        "accounting.voucher": {
            **edited, "id": voucher_id, "entry_type": "ordinary", "status": "draft",
            "entry_date": date(2027, 1, 5), "narration": "n", "lines": [],
        },
        "accounting.close_request": {
            "id": uuid.uuid7(), "society_id": society_id, "kind": "close_period",
            "year_id": year_id, "period_id": period_id, "status": "proposed", "reason": "r",
            "created_at": now,
        },
        "accounting.period_snapshot": {
            "id": snapshot_id, "society_id": society_id, "period_id": period_id, "entry_count": 1,
            "digest": "d", "closed_at": now,
        },
        "accounting.period_snapshot_balance": {
            "id": uuid.uuid7(), "society_id": society_id, "snapshot_id": snapshot_id,
            "account_id": bank_id, "fund_id": fund_id, "debit": 10, "credit": 0,
        },
        "billing.opening_balance": {
            **edited, "id": uuid.uuid7(), "status": "draft", "interest_known": True, "lines": [],
            "dues": [], "advances": [],
        },
        "billing.brought_due": {
            **edited, "id": uuid.uuid7(), "unit_id": unit_id, "principal": 5, "interest": 0,
            "advance": 0,
        },
        "billing.receivable_account": {
            "id": account_id, "society_id": society_id, "kind": "member", "party_id": party_id,
            "unit_id": unit_id, "opened_on": date(2027, 1, 1), "created_at": now,
        },
        "billing.open_item": {
            "id": item_id, "society_id": society_id, "account_id": account_id,
            "source_type": "opening", "source_id": uuid.uuid7(), "due_on": date(2026, 1, 1),
            "original_due_on": date(2026, 1, 1), "interest_known": True, "component_count": 1,
            "total": 5, "entry_id": entry_id, "created_at": now,
        },
        "billing.open_item_component": {
            "id": component_id, "society_id": society_id, "item_id": item_id, "kind": "principal",
            "fund_id": fund_id, "bears_interest": True, "amount": 5,
        },
        "billing.advance": {
            "id": advance_id, "society_id": society_id, "account_id": account_id,
            "source_type": "opening", "source_id": uuid.uuid7(), "fund_id": fund_id, "amount": 5,
            "entry_id": entry_id, "created_at": now,
        },
        "billing.account_tenure": {
            "id": uuid.uuid7(), "society_id": society_id, "account_id": account_id,
            "tenure_id": tenure_id, "created_at": now,
        },
        "billing.policy": {
            "id": policy_id, "society_id": society_id, "number": 1, "starts_on": first, "months": 1,
            "due_days": 9, "grace_days": 0, "interest_percent": 12,
            "settling_order": "principal_first", "round_to_rupee": False, "bounce_charge": 0,
            "decision": "d", "created_at": now,
        },
        "billing.charge_head": {
            **edited, "id": head_id, "name": "Water", "purpose": "water", "fund_id": fund_id,
            "bears_interest": True, "counts_for_gst": True, "position": 1, "active": True,
        },
        "billing.charge_policy": {
            "id": uuid.uuid7(), "society_id": society_id, "head_id": head_id, "starts_on": first,
            "per": "month", "rule": {}, "applies_to": {}, "decision": "d", "accepted": [],
            "created_at": now,
        },
        "billing.reading": {
            "id": uuid.uuid7(), "society_id": society_id, "head_id": head_id, "unit_id": unit_id,
            "starts_on": first, "quantity": 1, "created_at": now,
        },
        "billing.bill_run": {
            **edited, "id": run_id, "kind": "regular", "starts_on": first, "months": 1,
            "bill_date": first, "due_on": first, "policy_id": policy_id, "head_ids": [],
            "left_out": [], "status": "draft", "attempt": 1, "issued_up_to": 0,
        },
        "billing.bill_run_item": {
            "id": uuid.uuid7(), "society_id": society_id, "run_id": run_id, "attempt": 1,
            "position": 0, "unit_id": unit_id, "lines": [], "charges": 5, "interest": 0, "tax": 0,
            "total": 5, "problems": [], "created_at": now,
        },
        "billing.invoice": {
            **numbered, "id": invoice_id, "kind": "regular", "run_id": run_id,
            "account_id": account_id, "unit_id": unit_id, "flat": "A", "billed_to": "B",
            **of_january, "bill_date": first, "due_on": first, "brought_forward": 0,
            "policy_id": policy_id,
        },
        "billing.invoice_line": {
            **line, "invoice_id": invoice_id, "head_id": head_id, "inputs": {},
        },
        "billing.billed_period": {
            "id": uuid.uuid7(), "society_id": society_id, "unit_id": unit_id, "head_id": head_id,
            "invoice_id": invoice_id, "period": Range(first, date(2027, 2, 1)),
        },
        "billing.interest_charge": {
            "id": uuid.uuid7(), "society_id": society_id, "component_id": component_id,
            "days": Range(first, date(2027, 2, 1)), "principal": 5, "percent": 12, "amount": 1,
            "charged_as": component_id, "created_at": now,
        },
        "billing.note": {
            **numbered, "id": note_id, "kind": "credit_note", "cause": "waiver", "reason": "r",
            "account_id": account_id, "note_date": first,
        },
        "billing.note_line": {**line, "note_id": note_id},
        "billing.adjustment": {
            **edited, "id": uuid.uuid7(), "kind": "write_off", "account_id": account_id,
            "on_date": first, "details": {}, "total": 5, "reason": "r", "status": "submitted",
        },
        "billing.tax_line": {
            "id": uuid.uuid7(), "society_id": society_id, "document_type": "invoice",
            "document_id": invoice_id, "service_code": "999598", "treatment": "exempt",
            "method": "whole", "rule_version": "1", "taxable": 5, "rate": 0, "central": 0,
            "state": 0, "integrated": 0,
        },
        "billing.tax_month": {
            "id": uuid.uuid7(), "society_id": society_id, "unit_id": unit_id, "month": first,
            "document_id": invoice_id, "counted": 5, "taxed": 0,
        },
        "billing.credit": {
            "id": credit_id, "society_id": society_id, "account_id": account_id,
            "source_type": "advance", "source_id": advance_id, "amount": 1, "effective_on": first,
            "entered_on": first, "entry_id": entry_id, "created_at": now,
        },
        "billing.allocation": {
            "id": uuid.uuid7(), "society_id": society_id, "credit_id": credit_id,
            "component_id": component_id, "amount": 1,
        },
        "billing.advance_use": {
            "id": uuid.uuid7(), "society_id": society_id, "advance_id": advance_id,
            "kind": "applied", "amount": 1, "credit_id": credit_id,
        },
        "payments.incoming_payment": {
            **edited, "id": payment_id, "method": "cash", "amount": 5, "funds": {},
            "money_account_id": bank_id, "paid_on": first, "received_on": first,
            "entered_on": first, "entry_id": entry_id, "status": "received",
        },
        "payments.receipt": {
            "id": uuid.uuid7(), "society_id": society_id, "payment_id": payment_id,
            "account_id": account_id, "year_id": year_id, "serial": 1, "number": "1",
            "receipt_date": first, "amount": 5, "advance": 0, "member": "m",
            "entry_id": entry_id, "created_at": now,
        },
        "payments.bank_account": {
            **edited, "id": bank_account_id, "ledger_account_id": bank_id, "bank_name": "b",
            "number_end": "0001",
        },
        "payments.bank_statement": {
            "id": statement_id, "society_id": society_id, "bank_account_id": bank_account_id,
            "file_name": "f", "from_on": first, "until_on": first, "opening": 0, "closing": 10,
            "line_count": 1, "added": 1, "created_at": now,
        },
        "payments.statement_line": {
            "id": statement_line_id, "society_id": society_id, "bank_account_id": bank_account_id,
            "statement_id": statement_id, "booked_on": first, "amount": 10, "description": "d",
            "fingerprint": "f",
        },
        "payments.carried_item": {
            "id": uuid.uuid7(), "society_id": society_id, "bank_account_id": bank_account_id,
            "dated_on": first, "amount": 5, "description": "d", "created_at": now,
        },
        "payments.reconciliation": {
            **edited, "id": uuid.uuid7(), "bank_account_id": bank_account_id, "as_of": first,
            "book_balance": 10, "bank_balance": 10, "figures": {}, "status": "submitted",
        },
        "payments.reconciliation_match": {
            "id": match_id, "society_id": society_id, "bank_account_id": bank_account_id,
            "how": "person", "created_at": now,
        },
        "payments.match_line": [
            {
                "id": uuid.uuid7(), "society_id": society_id, "match_id": match_id,
                "statement_line_id": at_bank, "journal_line_id": in_books, "amount": 10,
                "dated_on": day,
            }
            for at_bank, in_books, day in (
                (statement_line_id, None, first), (None, journal_line_id, date(2027, 1, 5)),
            )
        ],
        "payments.line_voucher": {
            "id": uuid.uuid7(), "society_id": society_id, "statement_line_id": statement_line_id,
            "voucher_id": voucher_id, "created_at": now,
        },
        "expenses.expense_policy": {
            **edited, "id": uuid.uuid7(), "restricted_second": True, "over_budget": "warn",
            "decision": "d", "status": "proposed",
        },
        "expenses.vendor": {
            **edited, "id": vendor_id, "party_id": party_id, "kind": "business",
            "individual": False, "payment_days": 15, "active": True,
        },
        "expenses.vendor_bank": {
            **edited, "id": uuid.uuid7(), "vendor_id": vendor_id, "holder": "h",
            "account_encrypted": "x", "ifsc": "AAAA0000000", "status": "proposed",
        },
        "expenses.vendor_invoice": {
            **edited, "id": uuid.uuid7(), "kind": "invoice", "vendor_id": vendor_id,
            "their_number": "1", "number_key": "1", "invoice_date": first, "fiscal_year": 2026,
            "due_on": first, "narration": "n", "lines": [], "total": 5, "reverse_charge": False,
            "between_states": False, "tds_earlier": 0, "retention": 0, "status": "draft",
            "second_reasons": [], "alone": False,
        },
        "expenses.payment_voucher": {
            **edited, "id": uuid.uuid7(), "kind": "bills", "vendor_id": vendor_id,
            "method": "cash", "money_account_id": bank_id, "items": [], "amount": 5, "tds": 0,
            "net": 5, "purpose": "p", "status": "submitted", "second_reasons": [], "alone": False,
        },
        "expenses.vendor_item": {
            "id": vendor_item_id, "society_id": society_id, "vendor_id": vendor_id,
            "side": "payable", "fund_id": fund_id, "amount": 5, "taxed": False, "due_on": first,
            "entered_on": first, "document_kind": "opening", "document_id": entry_id,
            "entry_id": entry_id, "created_at": now,
        },
        "expenses.vendor_settlement": {
            "id": uuid.uuid7(), "society_id": society_id, "item_id": vendor_item_id, "amount": 1,
            "entered_on": first, "document_kind": "payment", "document_id": uuid.uuid7(),
            "entry_id": entry_id, "created_at": now,
        },
        "expenses.withholding": {
            **edited, "id": uuid.uuid7(), "vendor_id": vendor_id, "document_kind": "invoice",
            "document_id": uuid.uuid7(), "rule": "contract", "section": "s", "base": 5, "rate": 2,
            "amount": 1, "funds": {}, "withheld_on": first,
        },
        "expenses.budget": {
            **edited, "id": uuid.uuid7(), "year_id": year_id, "lines": [], "status": "draft",
        },
        "assets.maintenance_contract": {
            **edited, "id": uuid.uuid7(), "kind": "lift", "covers": "Both lifts",
            "company": "Example Lifts", "starts_on": first, "ends_on": first,
        },
        "announcements.notice": {
            **edited, "id": notice_id, "kind": "general", "title": "t", "body": "b",
            "urgent": False, "audience": {}, "show_until": first, "status": "draft",
        },
        "announcements.recipient": {
            "id": uuid.uuid7(), "society_id": society_id, "notice_id": notice_id,
            "user_account_id": uuid.uuid7(),
        },
        "notifications.message": {
            "id": message_id, "society_id": society_id, "template": "t", "category": "community",
            "title": "t", "body": "b", "source_type": "s", "source_id": uuid.uuid7(),
            "created_at": now,
        },
        "notifications.delivery": {
            "id": uuid.uuid7(), "society_id": society_id, "message_id": message_id,
            "user_account_id": uuid.uuid7(), "channel": "in_app", "status": "sent",
            "created_at": now,
        },
        "notifications.preference": {
            "id": uuid.uuid7(), "society_id": society_id, "user_account_id": uuid.uuid7(),
            "category": "community", "push": False, "updated_at": now,
        },
        "visitors.gate": {**edited, "id": gate_id, "name": "Main", "sort_key": "main"},
        "visitors.gate_rule": {
            **edited, "id": uuid.uuid7(), "no_answer": "call", "answer_minutes": 3,
        },
        "visitors.delivery_preference": {
            **edited, "id": uuid.uuid7(), "occupancy_id": occupancy_id, "choice": "ask",
        },
        "visitors.pass": {
            **edited, "id": pass_id, "unit_id": unit_id, "occupancy_id": occupancy_id,
            "kind": "guest", "visitor_name": "n", "people_count": 2, "admitted": 1,
            "valid_from": now, "valid_until": now + timedelta(hours=1), "code": "000001",
            "status": "issued",
        },
        "visitors.gate_entry": {
            **edited, "id": uuid.uuid7(), "gate_id": gate_id, "unit_id": unit_id,
            "occupancy_id": occupancy_id, "pass_id": pass_id, "kind": "guest",
            "status": "inside", "basis": "pass", "people_count": 1, "entered_at": now,
        },
        "visitors.incident": {
            **edited, "id": uuid.uuid7(), "gate_id": gate_id, "kind": "other",
            "description": "d",
        },
        "visitors.helper": {
            **edited, "id": helper_id, "number": "10001", "name": "n", "sort_key": "n",
            "kind": "maid",
        },
        "visitors.helper_flat": {
            **edited, "id": uuid.uuid7(), "helper_id": helper_id, "unit_id": unit_id,
            "occupancy_id": occupancy_id, "status": "active", "tell": True, "started_at": now,
        },
        "visitors.helper_stay": {
            **edited, "id": uuid.uuid7(), "helper_id": helper_id, "gate_id": gate_id,
            "entered_at": now, "exit_missed": False,
        },
        "audit.audit_record": {
            "id": uuid.uuid7(), "society_id": society_id, "occurred_at": now,
            "actor_kind": "system", "action": "a", "object_type": "o", "object_id": uuid.uuid7(),
            "changes": {}, "request_id": "r", "digest": "d",
        },
    }  # fmt: skip


def fill(database: Database, society_id: uuid.UUID, clock: FakeClock) -> dict[str, Any]:
    rows = sample_rows(society_id, clock)
    with database.society_transaction(context_for(society_id), FakeAccess()) as uow:
        for table in SOCIETY_TABLES:
            uow.session.execute(insert(table).values(rows[table.fullname]))
    return rows


def count(session: Session, table: Table) -> int:
    return session.execute(select(func.count()).select_from(table)).scalar_one()


@pytest.mark.parametrize("table", SOCIETY_TABLES, ids=names(SOCIETY_TABLES))
def test_a_society_table_shows_only_the_current_society(
    app_db: Database, clock: FakeClock, society_a: uuid.UUID, society_b: uuid.UUID, table: Table
) -> None:
    rows = fill(app_db, society_a, clock)[table.fullname]
    with app_db.transaction() as session:
        assert count(session, table) == 0
    with app_db.society_transaction(context_for(society_b), FakeAccess()) as uow:
        assert count(uow.session, table) == 0
    with app_db.society_transaction(context_for(society_a), FakeAccess()) as uow:
        assert count(uow.session, table) == (len(rows) if isinstance(rows, list) else 1)


@pytest.mark.parametrize("table", SOCIETY_TABLES, ids=names(SOCIETY_TABLES))
def test_a_row_cannot_be_written_for_another_society(
    app_db: Database, clock: FakeClock, society_a: uuid.UUID, society_b: uuid.UUID, table: Table
) -> None:
    row = sample_rows(society_b, clock)[table.fullname]
    with pytest.raises(DBAPIError, match="row-level security policy"):
        with app_db.society_transaction(context_for(society_a), FakeAccess()) as uow:
            uow.session.execute(insert(table).values(row))


@pytest.mark.parametrize("table", SOCIETY_TABLES, ids=names(SOCIETY_TABLES))
def test_a_row_cannot_be_moved_to_another_society(
    app_db: Database, clock: FakeClock, society_a: uuid.UUID, society_b: uuid.UUID, table: Table
) -> None:
    fill(app_db, society_a, clock)
    with pytest.raises(DBAPIError, match=r"row-level security policy|permission denied"):
        with app_db.society_transaction(context_for(society_a), FakeAccess()) as uow:
            uow.session.execute(update(table).values(society_id=society_b))


def test_a_bridge_row_is_also_shown_to_the_person_it_names(
    app_db: Database, clock: FakeClock, society_a: uuid.UUID, society_b: uuid.UUID
) -> None:
    rows = {society: fill(app_db, society, clock) for society in (society_a, society_b)}
    membership, invitation, role = (
        Base.metadata.tables[f"access.{name}"]
        for name in ("society_membership", "invitation", "role_assignment")
    )
    person = rows[society_a]["access.society_membership"]["user_account_id"]
    with app_db.transaction() as session:
        enter_user(session, person)
        assert session.scalars(select(membership.c.society_id)).all() == [society_a]
        assert (count(session, invitation), count(session, role)) == (0, 0)
        session.execute(text("SELECT set_config('app.contact_hashes', 'x,h', true)"))
        assert count(session, invitation) == 2
        # Being named allows reading only.
        assert session.execute(update(invitation).values(status="pending")).rowcount == 0  # type: ignore[attr-defined]
        assert session.execute(update(membership).values(display_name="x")).rowcount == 0  # type: ignore[attr-defined]
    with app_db.transaction() as session:
        session.execute(text("SELECT set_config('app.contact_hashes', '', true)"))
        assert (count(session, invitation), count(session, membership)) == (0, 0)


def test_a_foreign_key_cannot_point_at_another_society(
    app_db: Database, clock: FakeClock, society_a: uuid.UUID, society_b: uuid.UUID
) -> None:
    event_id = fill(app_db, society_a, clock)["core.outbox_event"]["id"]
    row = sample_rows(society_b, clock)["core.processed_event"] | {"event_id": event_id}
    with pytest.raises(DBAPIError, match="violates foreign key constraint"):
        with app_db.society_transaction(context_for(society_b), FakeAccess()) as uow:
            uow.session.execute(insert(Base.metadata.tables["core.processed_event"]).values(row))


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit.audit_record SET reason = 'x'",
        "DELETE FROM audit.audit_record",
        "TRUNCATE audit.audit_record",
    ],
)
def test_audit_records_are_append_only(
    app_db: Database, clock: FakeClock, society_a: uuid.UUID, statement: str
) -> None:
    fill(app_db, society_a, clock)
    with pytest.raises(ProgrammingError, match="permission denied"):
        with app_db.society_transaction(context_for(society_a), FakeAccess()) as uow:
            uow.session.execute(text(statement))


# What each role may read. Everything else must be refused.
READABLE = {
    "app": {
        *names(SOCIETY_TABLES),
        "core.outbox_dispatch",
        "platform.society_registry",
        "identity.session",
        "identity.user_account",
    },
    "identity": set(names(USER_TABLES)),
    "relay": {"core.outbox_dispatch"},
    "platform": {
        "audit.platform_audit_record",
        "platform.society_registry",
        "platform.staff_member",
        "core.outbox_dispatch",
        "core.platform_outbox_event",
        "core.platform_processed_event",
    },
}


@pytest.mark.parametrize("table", ALL_TABLES, ids=names(ALL_TABLES))
@pytest.mark.parametrize("role", READABLE)
def test_each_role_reads_only_what_it_needs(
    databases: dict[str, Database], role: str, table: Table
) -> None:
    def read() -> None:
        with databases[role].transaction() as session:
            count(session, table)

    if table.fullname in READABLE[role]:
        read()
    else:
        with pytest.raises(ProgrammingError, match="permission denied"):
            read()


# `retention` deletes, and sees of each record only how old it is. See tests/test_privacy.py.
@pytest.mark.parametrize("table", ALL_TABLES, ids=names(ALL_TABLES))
def test_the_deleting_role_reads_nothing_that_names_a_person(
    databases: dict[str, Database], table: Table
) -> None:
    if table.fullname == "privacy.deletion_run":
        return
    with pytest.raises(ProgrammingError, match="permission denied"):
        with databases["retention"].transaction() as session:
            session.execute(text(f"SELECT * FROM {table.fullname}"))


@pytest.mark.parametrize("role", READABLE)
@pytest.mark.parametrize("table", ALL_TABLES, ids=names(ALL_TABLES))
def test_no_role_can_delete(databases: dict[str, Database], role: str, table: Table) -> None:
    with pytest.raises(ProgrammingError, match="permission denied"):
        with databases[role].transaction() as session:
            session.execute(text(f"DELETE FROM {table.fullname}"))


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE core.outbox_dispatch SET society_id = NULL",
        "UPDATE core.outbox_dispatch SET event_type = 'x'",
        "INSERT INTO core.outbox_dispatch DEFAULT VALUES",
    ],
)
def test_the_relay_can_only_mark_dispatch_rows(relay_db: Database, statement: str) -> None:
    with pytest.raises(ProgrammingError, match="permission denied"):
        with relay_db.transaction() as session:
            session.execute(text(statement))


def dispatch_row(society_id: uuid.UUID | None, clock: FakeClock) -> dict[str, Any]:
    return {
        "event_id": uuid.uuid7(), "society_id": society_id, "event_type": "t",
        "queue": "default" if society_id else "platform",
        "created_at": clock.now(), "next_attempt_at": clock.now(),
    }  # fmt: skip


def test_dispatch_rows_are_split_between_the_roles(
    databases: dict[str, Database],
    app_db: Database,
    clock: FakeClock,
    society_a: uuid.UUID,
    society_b: uuid.UUID,
) -> None:
    for society in (society_a, society_b):
        with app_db.society_transaction(context_for(society), FakeAccess()) as uow:
            uow.session.execute(insert(OutboxDispatch).values(dispatch_row(society, clock)))
    with databases["platform"].transaction() as session:
        session.execute(insert(OutboxDispatch).values(dispatch_row(None, clock)))

    def visible(session: Session) -> set[uuid.UUID | None]:
        return set(session.scalars(select(OutboxDispatch.society_id)))

    with app_db.society_transaction(context_for(society_a), FakeAccess()) as uow:
        assert visible(uow.session) == {society_a}
    with databases["platform"].transaction() as session:
        assert visible(session) == {None}
    with databases["relay"].transaction() as session:
        assert visible(session) == {society_a, society_b, None}

    wrong: list[tuple[str, uuid.UUID | None]] = [("app", None), ("platform", society_a)]
    for role, society_id in wrong:
        with pytest.raises(DBAPIError, match="row-level security policy"):
            with databases[role].transaction() as session:
                session.execute(insert(OutboxDispatch).values(dispatch_row(society_id, clock)))


def test_a_transaction_cannot_change_society(
    app_db: Database, society_a: uuid.UUID, society_b: uuid.UUID
) -> None:
    with app_db.society_transaction(context_for(society_a), FakeAccess()) as uow:
        with pytest.raises(SocietyAlreadySet):
            enter_society(uow.session, context_for(society_b), FakeAccess())


def test_a_reused_connection_forgets_the_society(
    databases: dict[str, Database],
    database_name: str,
    clean: None,
    clock: FakeClock,
    society_a: uuid.UUID,
) -> None:
    url = databases["app"].engine.url.render_as_string(hide_password=False)
    single = Database(url, process="test-single", pool_size=1)
    fill(single, society_a, clock)
    with single.transaction() as session:
        assert session.scalar(text("SELECT core.current_society_id()")) is None
        assert count(session, OutboxEvent.__table__) == 0  # type: ignore[arg-type]
    single.close()


def test_interleaved_requests_on_few_connections_never_mix(
    databases: dict[str, Database], clean: None, clock: FakeClock
) -> None:
    url = databases["app"].engine.url.render_as_string(hide_password=False)
    small = Database(url, process="test-pool", pool_size=2, pool_timeout=30)
    societies = [uuid.uuid7() for _ in range(8)]
    for society in societies:
        fill(small, society, clock)

    def look(position: int) -> bool:
        society = societies[position % len(societies)]
        if position % 5 == 0:
            with small.transaction() as session:
                return count(session, OutboxEvent.__table__) == 0  # type: ignore[arg-type]
        with small.society_transaction(context_for(society), FakeAccess()) as uow:
            return list(uow.session.scalars(select(OutboxEvent.society_id))) == [society]

    check: Callable[[int], bool] = look
    with ThreadPoolExecutor(8) as threads:
        assert all(threads.map(check, range(400)))
    small.close()


def test_a_process_refuses_the_wrong_role(databases: dict[str, Database]) -> None:
    databases["app"].require_role("app")
    with pytest.raises(UnsafeDatabaseRole):
        databases["relay"].require_role("app")
