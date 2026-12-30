import type { Schemas } from "@hsp/api-client";
import { cleanup, screen, waitFor, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { m } from "../src/i18n";
import { at, GREEN, type Handler, noFaults, open } from "./harness";

const READ = ["society.profile.read", "society.structure.read", "expenses.invoice.read", "expenses.payment.read"];
const ACCOUNTANT = [
  ...READ, "expenses.invoice.prepare", "expenses.payment.prepare", "expenses.vendor.manage", "expenses.budget.prepare",
  "expenses.policy.propose", "accounting.period.read", "accounting.journal.read",
]; // prettier-ignore
const TREASURER = [
  ...READ, "expenses.invoice.approve", "expenses.payment.approve", "expenses.bank.approve", "expenses.budget.approve",
]; // prettier-ignore
const CHAIRMAN = [...READ, "expenses.invoice.second", "expenses.payment.second", "expenses.policy.approve"];

const decided = {
  prepared_by: "Esha", prepared_by_me: false, approved_by: null, approved_by_me: false, seconded_by: null,
  second_reasons: [], alone: false, decision_reason: null, cancel_asked: false, cancel_asked_by: null,
  cancel_asked_by_me: false, cancel_reason: null, cancel_on: null,
}; // prettier-ignore
const figures = {
  taxable: "60000.00", gst: "10800.00", rounding: "0.00", total: "70800.00", tds_base: "40000.00", tds: "400.00",
  retention: "0.00", advance_used: "20000.00", payable: "50400.00",
}; // prettier-ignore
const looked: Schemas["BillPreview"] = {
  figures, second_reasons: [], problems: [], warnings: [{ code: "advance_used", amount: "20000.00", name: null }],
}; // prettier-ignore
const bill = (more: Partial<Schemas["BillView"]> = {}): Schemas["BillView"] => ({
  ...decided, id: "bill-1", version: 1, kind: "invoice", status: "submitted", number: null, vendor_id: "v-1", vendor: "Rainbow Painters",
  their_number: "RP/31", invoice_date: "2026-12-20", due_on: "2027-01-04", narration: "Painting", total: "70800.00",
  unpaid: "0.00", against_id: null, reverse_charge: false, between_states: false, tds_rule: "contract", tds_earlier: "0.00",
  retention: "0.00", retention_due_on: null, resolution: null, file_id: null, file_name: null, entered_on: null, entry_id: null,
  gst: null, taxable: null, tds: null, advance_used: null, payable: null, now: looked,
  lines: [{ account_id: "5060", account: "Repairs", fund_id: "fund-g", fund: "General", amount: "60000.00", gst_rate: "18.00",
    gst: "10800.00", claim_gst: false, description: null, cost_centre_id: null }],
  ...more,
}); // prettier-ignore
const payment = (more: Partial<Schemas["VendorPaymentView"]> = {}): Schemas["VendorPaymentView"] => ({
  ...decided, id: "pay-1", kind: "bills", status: "submitted", number: null, vendor_id: "v-1", vendor: "Rainbow Painters",
  method: "bank_transfer", purpose: "Painting", amount: "50400.00", tds: "0.00", net: "50400.00", paid_on: null, reference: null,
  money_account: "Bank account", fund: null, tds_rule: null, entered_on: null, entry_id: null,
  settles: [{ label: "RP/31", side: "payable", fund: "General", amount: "50400.00", document_id: "bill-1" }],
  ...more,
}); // prettier-ignore
const vendor: Schemas["VendorView"] = {
  id: "v-1", version: 2, party_id: "p-1", name: "Rainbow Painters", kind: "business", individual: true, gstin: null, pan_end: "004Z",
  tds_rule: "contract", payment_days: 15, active: true, owed: "50400.00", held_back: "0.00", advance: "0.00",
}; // prettier-ignore
const account: Schemas["BankView"] = {
  id: "bank-1", holder: "Rainbow Painters", account: "000123456789", ifsc: "ABCD0000001", status: "approved",
  confirmed_how: "Called them", proposed_by: "Esha", proposed_by_me: false,
}; // prettier-ignore
const payable = (id: string, more: Partial<Schemas["PayableView"]> = {}): Schemas["PayableView"] => ({
  id, vendor_id: "v-1", vendor: "Rainbow Painters", side: "payable", source: "invoice", document_id: "bill-1", reference: "RP/31",
  fund_id: "fund-g", fund: "General", due_on: "2027-01-04", amount: "50400.00", unpaid: "50400.00", free: "50400.00", ...more,
}); // prettier-ignore
const policy = (more: Partial<Schemas["SpendingPolicyView"]> = {}): Schemas["SpendingPolicyView"] => ({
  second_above: null, alone_up_to: null, restricted_second: true, over_budget: "warn", decision: null, proposed: null, ...more,
}); // prettier-ignore
const choices = {
  expenses: [{ id: "5060", name: "5060 Repairs" }], assets: [], cash: [{ id: "1010", name: "Cash" }],
  banks: [{ id: "1020", name: "Bank account" }], buildings: [],
  funds: [{ id: "fund-g", name: "General", general: true, restricted: false, direct: false }],
  tds_rules: [{ key: "contract", name: "Contract work", section: "393(1), 6(i)" }],
} as unknown as Schemas["ChoicesView"]; // prettier-ignore

const BASE: Record<string, Handler> = {
  [`GET ${at("/expense-choices")}`]: () => [200, choices],
  [`GET ${at("/expenses-waiting")}`]: () => [200, { bills: 1, bills_second: 0, payments: 0, payments_second: 0, to_pay: 0 }],
  [`GET ${at("/expense-policy")}`]: () => [200, policy()],
  [`GET ${at("/vendors")}`]: () => [200, { items: [vendor] }],
  [`GET ${at("/vendors/v-1")}`]: () => [200, vendor],
  [`GET ${at("/vendors/v-1/bank-details")}`]: () => [200, { approved: account, proposed: null }],
  [`GET ${at("/vendor-bills")}`]: () => [200, { items: [bill()], next_cursor: null }],
  [`GET ${at("/vendor-payments")}`]: () => [200, { items: [payment()], next_cursor: null }],
  [`GET ${at("/financial-years")}`]: () => [200, { items: [{ id: "y", label: "2026-27", starts_on: "2026-04-01",
    ends_on: "2027-03-31", status: "open", periods: [] }], requests: [] }],
}; // prettier-ignore

const dialog = () => within(screen.getByRole("dialog"));

test("a bill shows its figures before it is handed in, and a second attempt makes no second bill", async () => {
  let refused = true;
  const { calls, user } = open(`/s/${GREEN}/vendor-bills/new`, {
    ...BASE,
    [`POST ${at("/vendor-bills/preview")}`]: () => [200, looked],
    [`POST ${at("/vendor-bills")}`]: () => [201, bill({ status: "draft" })],
    [`PUT ${at("/vendor-bills/bill-1")}`]: () => [200, bill({ status: "draft", version: 2 })],
    [`GET ${at("/vendor-bills/bill-1")}`]: () => [200, bill({ prepared_by_me: true })],
    [`POST ${at("/vendor-bills/bill-1/submit")}`]: () => {
      if (!refused) return [200, bill()];
      refused = false;
      return [503, { code: "service.unavailable", title: "x", type: "x", status: 503, request_id: "r", errors: [] }];
    },
  }, ACCOUNTANT); // prettier-ignore
  await user.selectOptions(await screen.findByLabelText(m.vendorBills.vendor), "v-1");
  await user.type(screen.getByLabelText(m.vendorBills.theirNumber), "RP/31");
  await user.type(screen.getByLabelText(m.vendorBills.narration), "Painting");
  await user.type(screen.getByLabelText(m.vendorBills.total), "70,800");
  await user.selectOptions(screen.getByLabelText(m.vendorBills.line(m.vendorBills.account, 1)), "5060");
  await user.type(screen.getByLabelText(m.vendorBills.line(m.vendorBills.amount, 1)), "60000");
  await user.type(screen.getByLabelText(m.vendorBills.line(m.vendorBills.gstRate, 1)), "18");
  expect(await screen.findByText(m.vendorBills.warnings.advance_used!("₹20,000", ""))).toBeTruthy();
  expect(within(screen.getByText(m.vendorBills.payable).closest("tr")!).getByRole("cell").textContent).toBe("50,400.00");
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.vendorBills.handIn }));
  await screen.findByRole("alert");
  await user.click(screen.getByRole("button", { name: m.vendorBills.handIn }));
  expect(await screen.findByText(m.decided.preparedByMe, { exact: false })).toBeTruthy();
  const sent = calls.filter((call) => call.route === `POST ${at("/vendor-bills")}`);
  expect(sent).toHaveLength(1);
  // The vendor's usual tax is chosen already, and the comma of thousands is no part of the amount.
  expect(sent[0]?.body).toMatchObject({ vendor_id: "v-1", total: "70800", tds_rule: "contract", lines: [{ account_id: "5060", gst_rate: "18" }] });
  expect(calls.find((call) => call.route.startsWith("PUT"))?.body).toMatchObject({ version: 1 });
});

test("the treasurer approves a bill, and is told when the chairman has to agree too", async () => {
  let now = bill({ second_reasons: ["above_limit"] });
  const { user } = open(`/s/${GREEN}/vendor-bills/bill-1`, {
    ...BASE,
    [`GET ${at("/vendor-bills/bill-1")}`]: () => [200, now],
    [`POST ${at("/vendor-bills/bill-1/approve")}`]: () => {
      now = { ...now, status: "seconding", approved_by: "Chitra", approved_by_me: true };
      return [200, now];
    },
  }, TREASURER); // prettier-ignore
  expect(await screen.findByText(m.decided.needsSecond(m.decided.reasons.above_limit))).toBeTruthy();
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.vendorBills.approve }));
  await user.click(dialog().getByRole("button", { name: m.vendorBills.approve }));
  expect(await screen.findByText(m.vendorBills.status.seconding)).toBeTruthy();
  expect(screen.queryByRole("button", { name: m.vendorBills.second })).toBeNull();
});

test("nobody is offered to approve their own bill, unless the society allows it for small amounts", async () => {
  const own = { ...BASE, [`GET ${at("/vendor-bills/bill-1")}`]: () => [200, bill({ prepared_by_me: true })] } as Record<string, Handler>;
  open(`/s/${GREEN}/vendor-bills/bill-1`, own, [...ACCOUNTANT, ...TREASURER]);
  expect(await screen.findByText(m.decided.needsOther)).toBeTruthy();
  expect(screen.queryByRole("button", { name: m.vendorBills.approve })).toBeNull();
  cleanup();
  open(`/s/${GREEN}/vendor-bills/bill-1`, { ...own, [`GET ${at("/expense-policy")}`]: () => [200, policy({ alone_up_to: "500.00" })] }, [
    ...ACCOUNTANT,
    ...TREASURER,
  ]);
  expect(await screen.findByRole("button", { name: m.vendorBills.approve })).toBeTruthy();
});

test("a payment settles what is free, leaves held back money alone, and is written down once paid", async () => {
  let now = payment({ status: "submitted", prepared_by_me: true });
  const { calls, user } = open(`/s/${GREEN}/vendor-payments/new?vendor=v-1`, {
    ...BASE,
    [`GET ${at("/payables")}`]: () => [200, { items: [
      payable("i-1", { free: "400.00" }), payable("i-2", { side: "retention", reference: "RP/30" }),
    ] }],
    [`POST ${at("/vendor-payments")}`]: () => [201, now],
    [`GET ${at("/vendor-payments/pay-1")}`]: () => [200, now],
    [`POST ${at("/vendor-payments/pay-1/record-paid")}`]: () => {
      now = { ...now, status: "paid", paid_on: "2026-12-30", reference: "UTR1" };
      return [200, now];
    },
  }, ACCOUNTANT); // prettier-ignore
  expect(((await screen.findByLabelText(m.vendorPayments.payNowOf("RP/31"))) as HTMLInputElement).value).toBe("400.00");
  expect((screen.getByLabelText(m.vendorPayments.payNowOf("RP/30")) as HTMLInputElement).value).toBe("");
  await noFaults();
  now = { ...now, status: "approved" };
  await user.click(screen.getByRole("button", { name: m.vendorPayments.handIn }));
  expect(await screen.findByText("000123456789")).toBeTruthy();
  expect(calls.find((call) => call.route === `POST ${at("/vendor-payments")}`)?.body).toMatchObject({
    kind: "bills", vendor_id: "v-1", money_account_id: "1020", items: [{ item_id: "i-1", amount: "400.00" }],
  }); // prettier-ignore
  await user.click(screen.getByRole("button", { name: m.vendorPayments.record }));
  await user.type(dialog().getByLabelText(m.vendorPayments.reference.bank_transfer), "UTR1");
  await user.click(dialog().getByRole("button", { name: m.common.save }));
  expect(await screen.findByText(m.vendorPayments.status.paid)).toBeTruthy();
});

test("the chairman agrees to a payment that the treasurer approved", async () => {
  let now = payment({ status: "seconding", approved_by: "Chitra", second_reasons: ["restricted_fund"] });
  const { user } = open(`/s/${GREEN}/vendor-payments/pay-1`, {
    ...BASE,
    [`GET ${at("/vendor-payments/pay-1")}`]: () => [200, now],
    [`POST ${at("/vendor-payments/pay-1/second")}`]: () => {
      now = { ...now, status: "approved", seconded_by: "Devan" };
      return [200, now];
    },
  }, CHAIRMAN); // prettier-ignore
  await user.click(await screen.findByRole("button", { name: m.vendorPayments.second }));
  await user.click(dialog().getByRole("button", { name: m.vendorPayments.second }));
  expect(await screen.findByText(m.vendorPayments.status.approved)).toBeTruthy();
  // Only the accountant writes down that it was paid.
  expect(screen.queryByRole("button", { name: m.vendorPayments.record })).toBeNull();
});

test("a new bank account is confirmed by somebody else, with how the vendor was asked", async () => {
  const proposed = { ...account, id: "bank-2", status: "proposed", confirmed_how: null } as const;
  const { calls, user } = open(`/s/${GREEN}/vendors/v-1`, {
    ...BASE,
    [`GET ${at("/vendors/v-1/bank-details")}`]: () => [200, { approved: null, proposed }],
    [`POST ${at("/vendor-bank-details/bank-2/approve")}`]: () => [200, { approved: account, proposed: null }],
  }, TREASURER); // prettier-ignore
  await user.click(await screen.findByRole("button", { name: m.vendors.confirm }));
  await noFaults();
  await user.type(dialog().getByLabelText(m.vendors.how), "Called them");
  await user.click(dialog().getByRole("button", { name: m.vendors.confirm }));
  await waitFor(() => expect(calls.find((call) => call.route.endsWith("/bank-2/approve"))?.body).toEqual({ how: "Called them" }));
});

test("ageing is compared with the books", async () => {
  const sums = { amounts: ["0.00", "50400.00", "0.00", "0.00", "0.00"], owed: "50400.00", held_back: "0.00", advance: "0.00" };
  let books = "50400.00";
  const ageing = () => ({
    as_of: "2026-12-30", rows: [{ vendor_id: "v-1", name: "Rainbow Painters", ...sums }], totals: sums,
    owed_in_books: books, held_back_in_books: "0.00", advance_in_books: "0.00",
  }); // prettier-ignore
  const { user } = open(`/s/${GREEN}/spending-reports`, { ...BASE, [`GET ${at("/vendor-ageing")}`]: () => [200, ageing()] }, ACCOUNTANT);
  expect(await screen.findByText(m.spendingReports.agrees)).toBeTruthy();
  await noFaults();
  books = "50000.00";
  await user.clear(screen.getByLabelText(m.spendingReports.asOf));
  await user.type(screen.getByLabelText(m.spendingReports.asOf), "2026-11-30");
  await user.click(screen.getByRole("button", { name: m.spendingReports.see }));
  expect(await screen.findByText(m.spendingReports.differs)).toBeTruthy();
});

test("tax that was kept back is paid with one challan for what is ticked", async () => {
  const row = (id: string): Schemas["TdsRow"] => ({
    id, vendor_id: "v-1", vendor: `Vendor ${id}`, pan: null, document_id: "bill-1", document: "RP/31", rule: "contract",
    section: "393(1)", base: "40000.00", rate: "1.00", amount: "400.00", withheld_on: "2026-12-20", due_on: "2027-01-07",
    deposited_on: null, challan: null, waiting: false,
  }) as Schemas["TdsRow"]; // prettier-ignore
  const { calls, user } = open(`/s/${GREEN}/spending-reports?show=tds`, {
    ...BASE,
    [`GET ${at("/tds-to-pay")}`]: () => [200, { items: [row("a"), row("b")], total: "800.00" }],
    [`GET ${at("/tds-register")}`]: () => [200, { items: [row("a"), row("b")], total: "800.00" }],
    [`POST ${at("/vendor-payments")}`]: () => [201, payment({ kind: "tax", vendor: null, vendor_id: null })],
    [`GET ${at("/vendor-payments/pay-1")}`]: () => [200, payment({ kind: "tax", vendor: null, vendor_id: null })],
  }, ACCOUNTANT); // prettier-ignore
  await user.click(await screen.findByLabelText(m.spendingReports.choose("Vendor b", "₹400")));
  await screen.findByText("1%", { selector: "tr:first-child td" });
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.spendingReports.payTax }));
  await user.click(dialog().getByRole("button", { name: m.vendorPayments.handIn }));
  await waitFor(() =>
    expect(calls.find((call) => call.route === `POST ${at("/vendor-payments")}`)?.body).toMatchObject({ kind: "tax", withholding_ids: ["a"] }),
  );
});

test("a budget is entered beside the accounts, and only spending can go too far", async () => {
  const line = (account_id: string, name: string, more: object) => ({
    account_id, name, fund_id: "fund-g", fund: "General", income: false, planned: "100.00", actual: "150.00", waiting: "0.00",
    left: "-50.00", ...more,
  }); // prettier-ignore
  const chart = (id: string, name: string, type: string) => ({
    id, version: 1, code: id, name, type, parent_id: null, heading: false, control: null, money: null, system_key: null,
    fund_id: null, active: true,
  }); // prettier-ignore
  const { calls, user } = open(`/s/${GREEN}/budget`, {
    ...BASE,
    [`GET ${at("/accounts")}`]: () => [200, { items: [chart("5060", "Repairs", "expense"), chart("4010", "Service charges", "income")] }],
    [`GET ${at("/funds")}`]: () => [200, { items: [{ id: "fund-g", version: 1, name: "General", purpose: "x", general: true,
      restricted: false, treatment: "through_statement", balance_account_id: "3900", active: true }] }],
    [`GET ${at("/budget")}`]: () => [200, { year_id: "y", decision: "Meeting", draft: null,
      rows: [line("5060", "Repairs", {}), line("4010", "Service charges", { income: true })] }],
    [`PUT ${at("/budget")}`]: () => [200, { id: "b", version: 1, status: "draft", lines: [], decision: null }],
  }, ACCOUNTANT); // prettier-ignore
  expect((await screen.findByText("Repairs")).closest("tr")?.className).toBe("off");
  expect(screen.getByText("Service charges").closest("tr")?.className).toBe("");
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.budget.enter }));
  const repairs = await screen.findByLabelText(m.budget.amount("Repairs"));
  await user.clear(repairs);
  await user.type(repairs, "1,200");
  await user.clear(screen.getByLabelText(m.budget.amount("Service charges")));
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.vendorBills.save }));
  await waitFor(() =>
    expect(calls.find((call) => call.route.startsWith("PUT"))?.body).toEqual({
      year_id: "y", version: 0, decision: null, lines: [{ account_id: "5060", fund_id: "fund-g", amount: "1200" }],
    }),
  ); // prettier-ignore
});

test("other rules for approval are proposed, with empty limits as none", async () => {
  const { calls, user } = open(`/s/${GREEN}/spending-rules`, {
    ...BASE,
    [`POST ${at("/expense-policies")}`]: () => [201, policy()],
  }, ACCOUNTANT); // prettier-ignore
  expect(await screen.findByText(m.spendingRules.undecided)).toBeTruthy();
  await user.click(screen.getByRole("button", { name: m.spendingRules.propose }));
  await noFaults();
  await user.type(dialog().getByLabelText(m.spendingRules.above), "50,000");
  await user.type(dialog().getByLabelText(m.spendingRules.decision), "Meeting of March");
  await user.click(dialog().getByRole("button", { name: m.common.save }));
  await waitFor(() =>
    expect(calls.find((call) => call.route === `POST ${at("/expense-policies")}`)?.body).toEqual({
      second_above: "50000", alone_up_to: null, restricted_second: true, over_budget: "warn", decision: "Meeting of March",
    }),
  ); // prettier-ignore
});

test("the scan of a bill opens in a tab that was opened by the click", async () => {
  const replace = vi.fn();
  vi.spyOn(window, "open").mockReturnValue({ location: { replace }, close: vi.fn(), opener: window } as unknown as Window);
  const { user } = open(`/s/${GREEN}/vendor-bills/bill-1`, {
    ...BASE,
    [`GET ${at("/vendor-bills/bill-1")}`]: () => [200, bill({ file_id: "f", file_name: "bill.pdf" })],
    [`POST ${at("/vendor-bills/bill-1/link")}`]: () => [200, { url: "https://files.example/x", expires_at: "2026-12-30T10:00:00Z" }],
  }, TREASURER); // prettier-ignore
  await user.click(await screen.findByRole("button", { name: m.vendorBills.openFile("bill.pdf") }));
  await waitFor(() => expect(replace).toHaveBeenCalledWith("https://files.example/x"));
});

test("without the permissions of this module nothing of it is shown", async () => {
  open(`/s/${GREEN}`, {}, ["society.profile.read", "society.structure.read"]);
  await screen.findByText(m.nav.overview ?? "Overview").catch(() => null);
  expect(screen.queryByText(m.expensesNav.label)).toBeNull();
});
