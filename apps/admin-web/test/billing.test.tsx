import type { Schemas } from "@hsp/api-client";
import { spanName } from "@hsp/domain";
import { screen, waitFor, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { readList } from "../src/features/billing/rules";
import { m } from "../src/i18n";
import { at, GREEN, type Handler, noFaults, open, problem } from "./harness";

const READ = [
  "society.profile.read", "society.structure.read", "accounting.period.read", "accounting.journal.read",
  "billing.account.read", "payments.receipt.read",
]; // prettier-ignore
const ACCOUNTANT = [
  ...READ, "billing.adjustment.prepare", "billing.charge.manage", "billing.run.prepare", "payments.deposit.confirm",
  "payments.receipt.record",
]; // prettier-ignore
const TREASURER = [
  ...READ, "billing.adjustment.approve", "billing.run.approve", "payments.cancellation.approve", "payments.deposit.confirm",
]; // prettier-ignore

const item = (flat: string, more: Partial<Schemas["RunItemView"]> = {}): Schemas["RunItemView"] => ({
  unit_id: `unit-${flat}`, flat, party_name: "Farah Khan", charges: "2925.00", interest: "0.00", tax: "0.00",
  total: "2925.00", previous: "2925.00", problems: [], left_out: false, invoice_id: null,
  lines: [
    { name: "Service charges", amount: "2500.00", inputs: { times: "1", amount: "2500.00" } },
    { name: "Water", amount: "425.00", inputs: { times: "1", total: "3400", weight: "1", of_all: "8" } },
  ],
  ...more,
}); // prettier-ignore
const run = (more: Partial<Schemas["RunDetail"]> = {}): Schemas["RunDetail"] => ({
  id: "run-1", version: 3, kind: "regular", status: "submitted", starts_on: "2027-01-01", months: 1,
  bill_date: "2027-01-01", due_on: "2027-01-15", head_ids: [], left_out: [], reason: null, problem: null, bills: 2,
  problems: 0, charges: "5850.00", interest: "0.00", tax: "0.00", total: "5850.00", issued: 0, issued_total: "0.00",
  prepared_by: "Esha", prepared_by_me: false, decided_by: null, decision_reason: null,
  items: [item("A-101"), item("A-102")], ...more,
}); // prettier-ignore
const payment = (more: Partial<Schemas["PaymentView"]> = {}): Schemas["PaymentView"] => ({
  id: "pay-1", method: "cheque", status: "in_hand", amount: "3425.00", payer: null, reference: "261221",
  bank_name: "Invented Bank", cheque_date: "2026-12-11", note: null, money_account_id: null, paid_on: "2026-12-11",
  received_on: "2026-12-11", entered_on: "2026-12-11", cleared_on: null, in_bank_on: null, bounced_on: null, bounce_reason: null,
  cancelled_on: null, cancel_reason: null, cancel_asked: false, cancel_asked_by: null, cancel_asked_by_me: false,
  recorded_by: "Esha", recorded_by_me: false,
  receipts: [{ id: "receipt-1", number: "RC/2026-27/00017", receipt_date: "2026-12-11", account_id: "acc-1",
    flat: "A-101", member: "Farah Khan", amount: "3425.00", advance: "0.00" }],
  ...more,
}); // prettier-ignore
const holder = {
  id: "acc-1", flat: "A-101", party_name: "Farah Khan", opened_on: "2026-04-01", closed_to_bills_on: null,
  owed: "3425.00", advance: "0.00",
}; // prettier-ignore
const money = (id: string, name: string, kind: string) => ({
  id, version: 1, code: id, name, type: "asset", parent_id: null, heading: false, control: null, money: kind,
  system_key: null, fund_id: null, active: true,
}); // prettier-ignore
const head = (id: string, name: string, more: Partial<Schemas["ChargeHeadView"]> = {}): Schemas["ChargeHeadView"] => ({
  id, version: 1, name, purpose: "service", fund_id: "fund-g", income_account_id: "4010", bears_interest: true,
  counts_for_gst: true, position: 1, active: true,
  prices: [{ id: `${id}-price`, starts_on: "2026-04-01", ends_on: null, per: "month", rule: { method: "fixed", amount: "2500.00" },
    applies_to: { node_ids: [], unit_kinds: [], occupancy: null, only_with_lift: false }, decision: "General meeting",
    accepted: [], created_at: "2026-04-01T05:00:00Z" }],
  ...more,
}); // prettier-ignore

const BASE: Record<string, Handler> = {
  [`GET ${at("/accounts")}`]: () => [200, { items: [money("1010", "Cash", "cash"), money("1020", "Bank account", "bank")] }],
  [`GET ${at("/funds")}`]: () => [200, { items: [{ id: "fund-g", version: 1, name: "General", purpose: "x", general: true,
    restricted: false, treatment: "through_statement", balance_account_id: "3900", active: true }] }],
  [`GET ${at("/financial-years")}`]: () => [200, { items: [{ id: "y", label: "2026-27", starts_on: "2026-04-01",
    ends_on: "2027-03-31", status: "open", periods: [] }], requests: [] }],
  [`GET ${at("/receivable-accounts")}`]: () => [200, { items: [holder], owed: "3425.00", advance: "0.00" }],
  [`GET ${at("/charge-heads")}`]: () => [200, { items: [head("head-1", "Service charges"), head("head-2", "Water")] }],
  [`GET ${at("/payments/pay-1")}`]: () => [200, payment()],
}; // prettier-ignore

test("months of a bill are named as people say them", () => {
  expect(spanName("2026-12-01")).toBe("December 2026");
  expect(spanName("2026-10-01", 3)).toBe("October to December 2026");
  expect(spanName("2026-12-01", 3)).toBe("December 2026 to February 2027");
});

test("amounts for each flat are read from pasted lines", () => {
  const flats = new Map([["a-101", "u1"], ["tower b 2", "u2"]]);
  expect(readList("A-101 1500\nTower B 2,\t1,250.50\n\n", flats)).toEqual({
    amounts: [{ unit_id: "u1", amount: "1500" }, { unit_id: "u2", amount: "1250.50" }],
    wrong: [],
  });
  expect(readList("A-999 10\nA-101 ten", flats).wrong).toEqual(["A-999 10", "A-101 ten"]);
});

test("the accountant prepares bills and leaves out a flat that cannot be billed", async () => {
  let now = run({
    status: "draft", prepared_by_me: true, problems: 1,
    items: [item("A-101"), item("A-102", { problems: [{ code: "no_reading", charge: "Water" }] })],
  }); // prettier-ignore
  const { calls, user } = open(`/s/${GREEN}/bills`, {
    ...BASE,
    [`GET ${at("/bill-runs")}`]: () => [200, { items: [] }],
    [`POST ${at("/bill-runs")}`]: () => [201, now],
    [`GET ${at("/bill-runs/run-1")}`]: () => [200, now],
    [`PUT ${at("/bill-runs/run-1")}`]: () => {
      now = { ...now, version: 4, problems: 0, left_out: ["unit-A-102"], items: [now.items[0]!, { ...now.items[1]!, left_out: true }] };
      return [200, now];
    },
    [`POST ${at("/bill-runs/run-1/submit")}`]: () => {
      now = { ...now, status: "submitted" };
      return [200, now];
    },
  }, ACCOUNTANT); // prettier-ignore
  await user.click(await screen.findByRole("button", { name: m.bills.prepare }));
  await noFaults();
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: m.bills.prepare }));
  expect(await screen.findByText(m.bills.wrong(1))).toBeTruthy();
  expect(calls.find((call) => call.route === `POST ${at("/bill-runs")}`)?.body).toMatchObject({ kind: "regular", due_on: null, head_ids: [] });
  expect(screen.getByText(`Water: ${m.bills.problem.no_reading}`)).toBeTruthy();
  expect((screen.getByRole("button", { name: m.bills.handIn }) as HTMLButtonElement).disabled).toBe(true);
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.bills.explain("A-101") }));
  expect(screen.getByText("One of 8 equal parts of ₹3,400")).toBeTruthy();
  await user.click(screen.getByRole("button", { name: m.common.close }));
  await user.click(screen.getByLabelText(m.bills.leaveOutFlat("A-102")));
  await waitFor(() => expect(screen.queryByText(m.bills.wrong(1))).toBeNull());
  expect(calls.find((call) => call.route.startsWith("PUT"))?.body).toMatchObject({ version: 3, left_out: ["unit-A-102"] });
  await user.click(screen.getByRole("button", { name: m.bills.handIn }));
  expect(await screen.findByText(m.bills.status.submitted)).toBeTruthy();
});

test("only somebody else approves bills, and a stop is explained", async () => {
  let now = run();
  const routes: Record<string, Handler> = {
    ...BASE,
    [`GET ${at("/bill-runs/run-1")}`]: () => [200, now],
    [`POST ${at("/bill-runs/run-1/approve")}`]: () => {
      now = run({ status: "issuing", problem: "accounting.period_not_open", decided_by: "Chitra", issued: 1 });
      return [200, now];
    },
    [`POST ${at("/bill-runs/run-1/continue")}`]: () => {
      now = run({ status: "issued", issued: 2, issued_total: "5850.00", items: [item("A-101", { invoice_id: "bill-1" })] });
      return [200, now];
    },
  };
  const { user } = open(`/s/${GREEN}/bills/runs/run-1`, routes, TREASURER);
  await user.click(await screen.findByRole("button", { name: m.bills.approve }));
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: m.bills.approve }));
  expect(await screen.findByText(m.errors["accounting.period_not_open"]!)).toBeTruthy();
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.bills.goOn }));
  expect(await screen.findByRole("link", { name: "A-101" })).toBeTruthy();
});

test("whoever prepared the bills cannot approve them", async () => {
  open(`/s/${GREEN}/bills/runs/run-1`, { ...BASE, [`GET ${at("/bill-runs/run-1")}`]: () => [200, run({ prepared_by_me: true })] }, [
    ...ACCOUNTANT, "billing.run.approve",
  ]); // prettier-ignore
  expect(await screen.findByText(m.bills.needsOther)).toBeTruthy();
  expect(screen.queryByRole("button", { name: m.bills.approve })).toBeNull();
});

test("a bill shows how it comes about and what is to be paid in all", async () => {
  open(`/s/${GREEN}/bills/bill-1`, {
    ...BASE,
    [`GET ${at("/invoices/bill-1")}`]: () => [200, {
      id: "bill-1", number: "BL/2026-27/00011", kind: "regular", flat: "A-201", billed_to: "Harpreet Singh",
      starts_on: "2026-10-01", ends_on: "2026-12-31", bill_date: "2026-10-01", due_on: "2026-10-15", total: "7561.00",
      state: "part_paid", unpaid: "61.00", account_id: "acc-1", replaces_id: null, brought_forward: "-500.00",
      payable: "7061.00", payment_note: "Pay to the society",
      lines: [
        { kind: "charge", name: "Service charges", amount: "7500.00", inputs: { times: "3", amount: "2500.00" } },
        { kind: "interest", name: "Interest", amount: "61.00", inputs: {} },
      ],
      interest: [{ reference: "BL/1", since: "2026-09-11", until: "2026-09-30", days: 20, principal: "7500.00", percent: "12.000000", amount: "61.00" }],
    }],
  }, TREASURER); // prettier-ignore
  expect(await screen.findByText("₹2,500, times 3")).toBeTruthy();
  expect(screen.getByText("October to December 2026")).toBeTruthy();
  expect(screen.getByRole("row", { name: `${m.bill.beforeAdvance} -500.00` })).toBeTruthy();
  expect(screen.getByRole("row", { name: `${m.bill.payable} 7,061.00` })).toBeTruthy();
  expect(screen.getByText(m.bill.unpaid("₹61"))).toBeTruthy();
  await noFaults();
});

test("a receipt is saved as a PDF under its number", async () => {
  URL.createObjectURL = () => "blob:receipt";
  const saved: string[] = [];
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    saved.push(this.download);
  });
  const { user } = open(`/s/${GREEN}/receipts/receipt-1`, {
    ...BASE,
    [`GET ${at("/receipts/receipt-1")}`]: () => [200, { ...payment().receipts[0], ...payment(), id: "receipt-1", number: "RC/1", payment_total: "3425.00" }],
    [`GET ${at("/receipts/receipt-1/pdf")}`]: () => [200, "%PDF-"],
  }, TREASURER); // prettier-ignore
  await user.click(await screen.findByRole("button", { name: m.bill.download }));
  await waitFor(() => expect(saved).toEqual(["Receipt-RC-1.pdf"]));
});

test("a payment that looks recorded is only taken as another one when somebody says so", async () => {
  const { calls, user } = open(`/s/${GREEN}/receipts/new`, {
    ...BASE,
    [`POST ${at("/payments")}`]: (request) =>
      request.headers.get("idempotency-key") && calls.filter((call) => call.route === `POST ${at("/payments")}`).length === 1
        ? problem(409, "payments.looks_recorded")
        : [201, payment()],
    [`GET ${at("/receipts/receipt-1")}`]: () => [200, { ...payment().receipts[0], ...payment(), id: "receipt-1", payment_total: "3425.00" }],
  }, ACCOUNTANT); // prettier-ignore
  await user.type(await screen.findByLabelText(m.unitPicker.flat), "A-101");
  await user.click(await screen.findByRole("button", { name: "A-101" }));
  expect(await screen.findByText(m.receipts.owes("₹3,425"))).toBeTruthy();
  await user.selectOptions(screen.getByLabelText(m.receipts.method), "cheque");
  await user.type(screen.getByLabelText(m.receipts.amount), "3,425");
  await user.type(screen.getByLabelText(m.receipts.cheque), "261221");
  await user.type(screen.getByLabelText(m.receipts.chequeDate), "2026-12-11");
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.receipts.give }));
  await user.click(await screen.findByRole("button", { name: m.receipts.another }));
  expect(await screen.findByText(m.receipt.subject)).toBeTruthy();
  await noFaults();
  const sent = calls.filter((call) => call.route === `POST ${at("/payments")}`);
  expect(sent.map((call) => (call.body as Schemas["PaymentInput"]).not_the_same)).toEqual([false, true]);
  // Another content is another request.
  expect(new Set(sent.map((call) => call.request.headers.get("idempotency-key"))).size).toBe(2);
  expect(sent[0]!.body).toMatchObject({ amount: "3425", shares: [{ account_id: "acc-1", amount: "3425" }], money_account_id: null });
});

test("somebody other than who took a cheque says that it cleared", async () => {
  const { calls, user } = open(`/s/${GREEN}/receipts/payments/pay-1`, {
    ...BASE,
    [`GET ${at("/payments/pay-1")}`]: () => [200, payment({ recorded_by_me: true })],
    [`POST ${at("/payments/pay-1/bounce")}`]: () => problem(409, "payments.not_in_this_state"),
    [`POST ${at("/payments/pay-1/clear")}`]: () => [200, payment({ status: "cleared" })],
  }, ACCOUNTANT); // prettier-ignore
  expect(await screen.findByText(m.receipts.otherConfirms)).toBeTruthy();
  expect(screen.queryByRole("button", { name: m.receipts.clear })).toBeNull();
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.receipts.bounce }));
  await user.type(screen.getByLabelText(m.receipts.bounceReason), "No money");
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: m.receipts.bounce }));
  expect(await screen.findByText(m.errors["payments.not_in_this_state"]!)).toBeTruthy();
  expect(calls.at(-1)!.body).toMatchObject({ charge: true, reason: "No money" });
});

test("a price is looked at first, and a departure from the state's rules is confirmed", async () => {
  const { calls, user } = open(`/s/${GREEN}/charges`, {
    ...BASE,
    [`GET ${at("/billing-policies")}`]: () => [200, { items: [], interest_cap_percent: "21.000000" }],
    [`POST ${at("/charge-heads/head-1/preview")}`]: () => [200, {
      lines: [{ unit_id: "u1", flat: "A-101", amount: "2656.25", problem: null, inputs: { times: "1", rate: "3.125", size: "850", measure: "carpet" } }],
      total: "2656.25", departures: ["service_equal"],
    }],
    [`POST ${at("/charge-heads/head-1/prices")}`]: () => [201, head("head-1", "Service charges")],
  }, ACCOUNTANT); // prettier-ignore
  expect(await screen.findByText(m.charges.howNone)).toBeTruthy();
  await noFaults();
  await user.click(await screen.findByRole("button", { name: `${m.charges.setPrice}: Service charges` }));
  await user.selectOptions(screen.getByLabelText(m.charges.method), "area");
  await user.type(screen.getByLabelText(m.charges.rate), "3.125");
  await user.type(screen.getByLabelText(m.charges.decision), "General meeting");
  await user.click(screen.getByRole("button", { name: m.charges.look }));
  expect(await screen.findByText("850 sq ft at ₹3.125")).toBeTruthy();
  expect(screen.getByText(m.charges.departures.service_equal!)).toBeTruthy();
  await noFaults();
  await user.click(screen.getByLabelText(m.charges.accept));
  await user.click(screen.getByRole("button", { name: m.common.save }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(calls.find((call) => call.route.endsWith("/prices"))?.body).toMatchObject({
    rule: { method: "area", rate: "3.125", measure: "carpet" }, accepted: ["service_equal"], decision: "General meeting",
  }); // prettier-ignore
});

test("a paid bill can be corrected, and the treasurer decides", async () => {
  const detail = { ...holder, open_items: [], advances: [] };
  const due = {
    id: "due-1", source: "invoice", source_id: "bill-1", reference: "BL/1", due_on: "2026-10-15",
    original_due_on: "2026-10-15", interest_known: true, total: "2500.00", unpaid: "0.00",
    components: [{ id: "part-1", kind: "principal", charge: "Service charges", fund_id: "fund-g", amount: "2500.00", unpaid: "0.00" }],
  }; // prettier-ignore
  const asked = {
    id: "adj-1", kind: "credit_note", cause: "correction", status: "submitted", account_id: "acc-1", flat: "A-101",
    party_name: "Farah Khan", on: "2026-12-30", total: "250.00", reason: "Charged twice", prepared_by: "Esha",
    prepared_by_me: true, decided_by: null, decided_by_me: false, seconded_by: null, decision_reason: null, note_id: null,
  }; // prettier-ignore
  const { calls, user } = open(`/s/${GREEN}/dues/acc-1`, {
    ...BASE,
    [`GET ${at("/receivable-accounts/acc-1")}`]: (request) =>
      [200, new URL(request.url).searchParams.get("also_paid") ? { ...detail, open_items: [due] } : detail],
    [`GET ${at("/receivable-accounts/acc-1/statement")}`]: () => [200, {
      account: holder, start: "2026-01-01", end: "2026-12-30", opening: "0.00", closing: "0.00",
      rows: [
        { on: "2026-10-01", kind: "invoice", source_id: "bill-1", reference: "BL/1", amount: "2500.00", balance: "2500.00" },
        { on: "2026-10-05", kind: "receipt", source_id: "r", reference: "RC/1", amount: "-2500.00", balance: "0.00" },
      ],
    }],
    [`GET ${at("/invoices")}`]: () => [200, { items: [], next_cursor: null }],
    [`POST ${at("/adjustments")}`]: () => [201, asked],
    [`GET ${at("/adjustments")}`]: () => [200, { items: [asked, { ...asked, id: "adj-2", prepared_by_me: false, kind: "write_off", cause: null }], next_cursor: null }],
    [`POST ${at("/adjustments/adj-2/approve")}`]: () => [200, asked],
  }, [...ACCOUNTANT, "billing.adjustment.approve"]); // prettier-ignore
  expect(await screen.findByRole("row", { name: "5 Oct 2026 Receipt RC/1 2,500.00 0.00" })).toBeTruthy();
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.corrections.ask }));
  await user.type(await screen.findByLabelText(m.corrections.amountOf("Service charges")), "250");
  await user.type(screen.getByLabelText(m.common.reason), "Charged twice");
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.corrections.send }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  const sent = calls.find((call) => call.route === `POST ${at("/adjustments")}`)!;
  expect(sent.request.headers.get("idempotency-key")).toBeTruthy();
  expect(sent.body).toMatchObject({
    kind: "credit_note", cause: "correction", item_id: "due-1", amounts: [{ component_id: "part-1", amount: "250" }],
  }); // prettier-ignore
  await user.click(screen.getByRole("link", { name: m.billingNav.corrections }));
  // One's own request can be taken back, but not agreed to.
  const own = await screen.findByRole("article", { name: `${m.corrections.kinds.credit_note}, A-101` });
  expect(within(own).queryByRole("button", { name: m.corrections.approve })).toBeNull();
  const other = screen.getByRole("article", { name: `${m.corrections.kinds.write_off}, A-101` });
  await user.click(within(other).getByRole("button", { name: m.corrections.approve }));
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: m.corrections.approve }));
  await waitFor(() => expect(calls.some((call) => call.route.endsWith("/adj-2/approve"))).toBe(true));
  await noFaults();
});
