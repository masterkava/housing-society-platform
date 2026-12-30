import type { Schemas } from "@hsp/api-client";
import { screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { parseCsv } from "../src/features/csv";
import { DUES_TEMPLATE, readDues } from "../src/features/books/dues-file";
import { m } from "../src/i18n";
import { at, GREEN, type Handler, noFaults, open, problem } from "./harness";

const READ = ["accounting.period.read", "accounting.journal.read", "billing.account.read"];
const ACCOUNTANT = [
  ...READ,
  "accounting.chart.manage",
  "accounting.journal.create",
  "accounting.journal.reverse",
  "accounting.period.prepare",
  "billing.opening.prepare",
];
const TREASURER = [...READ, "accounting.journal.post", "accounting.period.close", "billing.opening.approve"];

const period = (number: number, status: string, kind = "month") => ({
  id: `period-${number}`,
  number,
  kind,
  starts_on: kind === "month" ? `2026-${String(number + 3).padStart(2, "0")}-01` : "2027-03-31",
  ends_on: "2026-04-30",
  status,
});
const year = {
  id: "year-1",
  label: "2026-27",
  starts_on: "2026-04-01",
  ends_on: "2027-03-31",
  status: "open",
  periods: [period(1, "closed"), period(2, "open"), period(3, "open"), period(4, "future"), period(5, "future"), period(13, "future", "adjustment")],
};
const request = {
  id: "request-1",
  kind: "close_period",
  period_id: "period-2",
  year_id: "year-1",
  status: "proposed",
  reason: "Everything is in",
  requested_by: "Esha",
  requested_by_me: false,
  requested_at: "2026-06-02T05:00:00Z",
  decided_by: null,
  decision_reason: null,
};
const account = (code: string, name: string, type: string, more = {}) => ({
  id: `account-${code}`, version: 1, code, name, type, parent_id: null, heading: false, control: null, money: null,
  system_key: null, fund_id: null, active: true, ...more,
}); // prettier-ignore
const accounts = [
  account("1000", "Cash and bank", "asset", { heading: true }),
  account("1020", "Bank account", "asset", { parent_id: "account-1000", money: "bank" }),
  account("2020", "Vendor payables", "liability", { control: "party" }),
  account("3030", "Sinking fund", "equity", { fund_id: "fund-s" }),
  account("5030", "Electricity", "expense"),
];
const fund = (id: string, name: string, general = false) => ({
  id, version: 1, name, purpose: "For something", general, restricted: !general, treatment: "direct",
  balance_account_id: general ? "account-3900" : "account-3030", active: true,
}); // prettier-ignore
const made = { year: "2026-27", year_closed: false, generated_at: "2026-06-02T05:00:00Z" };
const figure = (name: string, amount: string, previous = "0.00") => ({ name, amount, previous, code: null, account_id: null });

const BOOKS: Record<string, Handler> = {
  [`GET ${at("/financial-years")}`]: () => [200, { items: [year], requests: [request] }],
  [`GET ${at("/accounts")}`]: () => [200, { items: accounts }],
  [`GET ${at("/funds")}`]: () => [200, { items: [fund("fund-g", "General", true), fund("fund-s", "Sinking fund")] }],
  [`GET ${at("/deposits")}`]: () => [200, { items: [] }],
  [`GET ${at("/ledger-check")}`]: () => [
    200,
    { items: [{ key: "numbers", ok: true, detail: null }, { key: "open_items", ok: false, detail: "General: 5.00" }] },
  ],
  [`GET ${at("/opening-balance")}`]: () => [200, { opening: null }],
  [`GET ${at("/receivable-accounts")}`]: () => [200, { items: [], owed: "36500.00", advance: "0.00" }],
  [`GET ${at("/reports/receipts-payments")}`]: () => [
    200,
    {
      ...made, since: "2026-04-01", until: "2026-06-02", money: [], opening: "0.00", receipts: [],
      total_receipts: "0.00", payments: [], total_payments: "0.00", closing: "478344.75",
    },
  ],
  [`GET ${at("/reports/income-expenditure")}`]: () => [
    200,
    {
      ...made, since: "2026-04-01", until: "2026-06-02",
      income: [{ name: "Charges", rows: [{ ...figure("Service charges", "468000.00"), code: "4010", account_id: "account-4010" }], amount: "468000.00", previous: "0.00" }],
      expenses: [], total_income: figure("total", "468000.00"), total_expenses: figure("total", "470000.00"),
      surplus: figure("surplus", "-2000.00"),
    },
  ],
}; // prettier-ignore

const voucher = (more = {}) => ({
  id: "voucher-1", entry_type: "ordinary", status: "submitted", entry_date: "2026-06-02", narration: "Electricity, June",
  total: "1250.50", prepared_by: "Esha", prepared_by_me: false, updated_at: "2026-06-02T05:00:00Z", version: 1,
  reference: null, reason: null, lines: [], examined: examined(), submitted_at: null, decided_by: null,
  decided_at: null, decision_reason: null, entry_id: null, entry_number: null, ...more,
}); // prettier-ignore
const examined = (more = {}): Schemas["ExaminedView"] => ({
  lines: [], added_lines: 0, debit: "1250.50", credit: "1250.50", difference: "0.00", problems: [], ...more,
});

test("the books show the year and what waits for whom", async () => {
  const { calls, user } = open(`/s/${GREEN}/books`, {
    ...BOOKS,
    [`GET ${at("/accounting-periods/period-2/readiness")}`]: () => [
      200,
      { checks: [{ key: "numbers", ok: true, detail: null }], waiting_vouchers: 2, unidentified: "3000.00",
        notes: [{ key: "bank_confirmed", ok: false, detail: "Bank account" }] },
    ],
    [`POST ${at("/close-requests/request-1/approve")}`]: () => [204, null],
  }, TREASURER); // prettier-ignore
  await screen.findByText("₹4,78,344.75");
  expect(screen.getByText("₹36,500")).toBeTruthy();
  const may = screen.getByText("May 2026").closest("li")!;
  expect(within(may).getByText(m.books.waiting)).toBeTruthy();
  expect(await screen.findByText(m.books.check.open_items!)).toBeTruthy();
  expect(screen.getByText(m.books.wrong)).toBeTruthy();
  // The treasurer reopens and agrees. Preparing is the accountant's part.
  expect(screen.getByRole("button", { name: `${m.books.askReopen}: April 2026` })).toBeTruthy();
  expect(screen.queryByRole("button", { name: `${m.books.open}: July 2026` })).toBeNull();
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.books.approve }));
  expect(await screen.findByText(m.books.vouchersLeft(2))).toBeTruthy();
  expect(screen.getByText(m.books.unidentified("₹3,000"))).toBeTruthy();
  expect(screen.getByText(m.books.bankOpen("Bank account"))).toBeTruthy();
  await user.type(screen.getByLabelText(m.common.reason), "Compared with the bank");
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: m.books.approve }));
  await waitFor(() =>
    expect(calls.find((call) => call.route.endsWith("/approve"))?.body).toEqual({ reason: "Compared with the bank" }),
  );
});

test("the accountant opens months in order and asks to close the first open one", async () => {
  const { calls, user } = open(`/s/${GREEN}/books`, {
    ...BOOKS,
    [`GET ${at("/financial-years")}`]: () => [200, { items: [year], requests: [] }],
    [`POST ${at("/accounting-periods/period-4/open")}`]: () => [204, null],
  }, ACCOUNTANT); // prettier-ignore
  await user.click(await screen.findByRole("button", { name: `${m.books.open}: July 2026` }));
  await waitFor(() => expect(calls.some((call) => call.route.endsWith("/period-4/open"))).toBe(true));
  expect(screen.queryByRole("button", { name: `${m.books.open}: August 2026` })).toBeNull();
  expect(screen.getByRole("button", { name: `${m.books.askClose}: May 2026` })).toBeTruthy();
  expect(screen.queryByRole("button", { name: `${m.books.askClose}: June 2026` })).toBeNull();
});

test("the accountant starts the books", async () => {
  const { calls, user } = open(`/s/${GREEN}/books`, {
    [`GET ${at("/financial-years")}`]: () => [200, { items: [], requests: [] }],
    [`POST ${at("/books")}`]: () => problem(422, "request.invalid", [
      { field: "body.from_month", code: "first_of_month", message: "" },
    ]),
  }, ACCOUNTANT); // prettier-ignore
  await user.click(await screen.findByRole("button", { name: m.books.start }));
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: m.books.start }));
  expect(await screen.findByText(m.fields.first_of_month!)).toBeTruthy();
  expect(calls.at(-1)?.body).toMatchObject({ chart: "cooperative" });
});

test("the secretary sees what flats owe, but not the vouchers", async () => {
  open(`/s/${GREEN}/dues`, {
    [`GET ${at("/receivable-accounts")}`]: () => [200, {
      items: [{ id: "r-1", flat: "A-201", party_name: "Harpreet", opened_on: "2026-04-01", owed: "17150.00", advance: "0.00" }],
      owed: "17150.00", advance: "0.00",
    }],
    [`GET ${at("/dues-ageing")}`]: () => [200, {
      as_of: "2026-06-02", total: "17150.00", totals: ["0.00", "0.00", "0.00", "9000.00", "8150.00"],
      rows: [{ account_id: "r-1", flat: "A-201", party_name: "Harpreet", former: false, total: "17150.00", amounts: ["0.00", "0.00", "0.00", "9000.00", "8150.00"] }],
    }],
  }, ["accounting.period.read", "accounting.period.confirm", "billing.account.read"]); // prettier-ignore
  const row = (await screen.findByRole("link", { name: "A-201" })).closest("tr")!;
  expect(within(row).getByRole("cell", { name: "17,150.00" })).toBeTruthy();
  expect(within(row).getByRole("cell", { name: "8,150.00" })).toBeTruthy();
  expect(screen.getByRole("link", { name: m.booksNav.books })).toBeTruthy();
  expect(screen.queryByRole("link", { name: m.booksNav.vouchers })).toBeNull();
  await noFaults();
});

test("a voucher is examined while it is typed, and a second attempt does not store it twice", async () => {
  let right = false;
  const { calls, user } = open(`/s/${GREEN}/vouchers/new`, {
    ...BOOKS,
    [`POST ${at("/voucher-previews")}`]: () => [200, examined({
      debit: "1250.50", credit: "0.00", difference: "1250.50",
      problems: [
        { field: "body.lines.0.account_id", code: "fund_is_direct" },
        { field: "body.lines", code: "not_balanced" },
      ],
    })],
    [`POST ${at("/vouchers")}`]: () => [201, voucher({ status: "draft" })],
    [`PUT ${at("/vouchers/voucher-1")}`]: () => [200, voucher({ status: "draft", version: 2 })],
    [`POST ${at("/vouchers/voucher-1/submit")}`]: () =>
      right ? [200, voucher()] : problem(422, "request.invalid", [{ field: "body.lines", code: "not_balanced", message: "" }]),
    [`GET ${at("/vouchers/voucher-1")}`]: () => [200, voucher({ prepared_by_me: true })],
  }, ACCOUNTANT); // prettier-ignore
  await user.type(await screen.findByLabelText(m.ledger.narration), "Electricity, June");
  await user.selectOptions(screen.getByLabelText("Account, line 1"), "account-3030");
  // Choosing the balance account of a fund chooses the fund.
  expect((screen.getByLabelText("Fund, line 1") as HTMLSelectElement).value).toBe("fund-s");
  await user.selectOptions(screen.getByLabelText("Account, line 1"), "account-5030");
  await user.type(screen.getByLabelText("Debit, line 1"), "1,250.50");
  expect(await screen.findByText(m.fields.fund_is_direct!)).toBeTruthy();
  expect(screen.queryByText(m.fields.not_balanced!)).toBeNull();
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.voucher.handIn }));
  expect(await screen.findByText(m.fields.not_balanced!)).toBeTruthy();
  expect(calls.find((call) => call.route === `POST ${at("/vouchers")}`)?.body).toMatchObject({
    narration: "Electricity, June",
    reference: null,
    // The empty second row is left out.
    lines: [{ account_id: "account-5030", fund_id: "fund-s", debit: "1250.50", credit: "0" }],
  });
  right = true;
  await user.click(screen.getByRole("button", { name: m.voucher.handIn }));
  expect(await screen.findByText(m.voucherStatus.submitted)).toBeTruthy();
  expect(calls.filter((call) => call.route === `POST ${at("/vouchers")}`)).toHaveLength(1);
  expect(calls.find((call) => call.route.startsWith("PUT"))?.body).toMatchObject({ version: 1 });
});

test("only somebody else approves a voucher", async () => {
  let mine = false;
  const routes: Record<string, Handler> = {
    ...BOOKS,
    [`GET ${at("/vouchers/voucher-1")}`]: () => [200, voucher({ prepared_by_me: mine })],
    [`POST ${at("/vouchers/voucher-1/reject")}`]: () => {
      mine = true;
      return [200, voucher({ prepared_by_me: true })];
    },
  };
  const { calls, user } = open(`/s/${GREEN}/vouchers/voucher-1`, routes, TREASURER);
  expect(await screen.findByRole("button", { name: m.voucher.post })).toBeTruthy();
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.voucher.reject }));
  await user.type(screen.getByLabelText(m.common.reason), "The bill is missing");
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: m.voucher.reject }));
  expect(await screen.findByText(m.voucher.needsOther)).toBeTruthy();
  expect(screen.queryByRole("button", { name: m.voucher.post })).toBeNull();
  expect(calls.find((call) => call.route.endsWith("/reject"))?.body).toEqual({ reason: "The bill is missing" });
});

test("a statement shows the server's figures and keeps its choice in the address", async () => {
  const { calls, user } = open(`/s/${GREEN}/reports?since=2026-04-01&until=2026-06-02`, BOOKS, TREASURER);
  const row = (await screen.findByRole("link", { name: "4010 Service charges" })).closest("tr")!;
  expect(within(row).getByRole("cell", { name: "4,68,000.00" })).toBeTruthy();
  expect(screen.getByRole("row", { name: `${m.reports.deficit} -2,000.00 0.00` })).toBeTruthy();
  expect(screen.getByText(m.reports.provisional)).toBeTruthy();
  await noFaults();
  await user.selectOptions(screen.getByLabelText(m.ledger.fund), "fund-s");
  await user.click(screen.getByRole("button", { name: m.ledger.show }));
  await waitFor(() => expect(new URL(calls.at(-1)!.request.url).searchParams.get("fund_id")).toBe("fund-s"));
  expect(new URL(calls.at(-1)!.request.url).searchParams.get("since")).toBe("2026-04-01");
});

test("a file of old dues is read as Indians write it", () => {
  expect(readDues(parseCsv(DUES_TEMPLATE)).rows[0]).toEqual({
    flat: "A-101", due_on: "2026-03-10", reference: "MAR/0101", fund: "General", principal: "5200.00", interest: "0", tax: "0",
  }); // prettier-ignore
  expect(readDues(parseCsv("Flat;Charges\nA-1;5"))).toEqual({ rows: [], missing: ["Due on", "Fund"] });
});

test("the opening balances name the first day of the books, not of the year", async () => {
  const late = { ...year, periods: [{ ...period(9, "open"), starts_on: "2026-12-01" }] };
  open(`/s/${GREEN}/books/opening`, {
    ...BOOKS,
    [`GET ${at("/financial-years")}`]: () => [200, { items: [late], requests: [] }],
    [`GET ${at("/opening-balance")}`]: () => [200, { opening: null, brought: [] }],
  }, ACCOUNTANT); // prettier-ignore
  expect(await screen.findByText(m.opening.lead("1 Dec 2026"))).toBeTruthy();
});

test("old dues that came with the society's list are taken over into the draft", async () => {
  const brought = [
    { flat: "A-101", principal: "12500.00", interest: "850.00", advance: "0.00", since: "2025-10-10" },
    { flat: "A-102", principal: "400.00", interest: "0.00", advance: "0.00", since: null },
    { flat: "A-201", principal: "0.00", interest: "0.00", advance: "3000.00", since: null },
  ];
  const { calls, user } = open(`/s/${GREEN}/books/opening`, {
    ...BOOKS,
    [`GET ${at("/opening-balance")}`]: () => [200, { opening: null, brought }],
    [`PUT ${at("/opening-balance")}`]: () => [200, { opening: null, brought }],
  }, ACCOUNTANT); // prettier-ignore
  expect(await screen.findByText(m.opening.brought(3))).toBeTruthy();
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.opening.takeOver }));
  const dialog = within(screen.getByRole("dialog"));
  const day = dialog.getByLabelText(m.opening.takeOverDay);
  expect((day as HTMLInputElement).value).toBe("2026-04-01");
  await user.clear(day);
  await user.type(day, "2026-03-31");
  await user.click(dialog.getByRole("button", { name: m.opening.takeOver }));
  // Nothing is offered twice.
  await waitFor(() => expect(screen.queryByText(m.opening.brought(3))).toBeNull());
  await user.click(screen.getByRole("button", { name: m.opening.save }));
  await waitFor(() => expect(calls.some((call) => call.request.method === "PUT")).toBe(true));
  const sent = calls.find((call) => call.request.method === "PUT")!.body as { dues: unknown; advances: unknown };
  const due = { reference: null, fund: "General", tax: "0" };
  expect(sent.dues).toEqual([
    { ...due, flat: "A-101", due_on: "2025-10-10", principal: "12500.00", interest: "850.00" },
    { ...due, flat: "A-102", due_on: "2026-03-31", principal: "400.00", interest: "0.00" },
  ]);
  expect(sent.advances).toEqual([{ flat: "A-201", fund: "General", reference: null, amount: "3000.00" }]);
});

test("opening balances are saved as a draft and say what does not agree", async () => {
  let saved: object | null = null;
  const { calls, user } = open(`/s/${GREEN}/books/opening`, {
    ...BOOKS,
    [`GET ${at("/opening-balance")}`]: () => [200, { opening: saved, brought: [] }],
    [`PUT ${at("/opening-balance")}`]: () => {
      saved = {
        version: 1, status: "draft", on: "2026-04-01", interest_known: true, lines: [],
        dues: readDues(parseCsv(DUES_TEMPLATE)).rows, advances: [], debit: "0.00", credit: "0.00", difference: "0.00",
        agreements: [{ kind: "dues", fund_id: "fund-g", fund_name: "General", in_books: "0.00", by_flat: "13450.00", difference: "13450.00" }],
        problems: [
          { field: "body.dues.1.flat", code: "unknown_flat" },
          { field: "body.dues", code: "dues_differ" },
        ],
        prepared_by: "Esha", prepared_by_me: true, submitted_at: null, decided_by: null, decision_reason: null, entry_id: null,
      };
      return [200, { opening: saved, brought: [] }];
    },
  }, ACCOUNTANT); // prettier-ignore
  const input = await screen.findByLabelText(m.opening.file);
  await user.upload(input, new File(["Flat,Fund\nA-1,General"], "wrong.csv", { type: "text/csv" }));
  expect(await screen.findByText(m.opening.unreadable("Due on, Charges"))).toBeTruthy();
  await user.upload(input, new File([DUES_TEMPLATE], "dues.csv", { type: "text/csv" }));
  expect(await screen.findByRole("cell", { name: "5,200.00" })).toBeTruthy();
  await user.click(screen.getByRole("button", { name: m.opening.addDue }));
  await user.type(screen.getByLabelText(m.opening.flat), "B-102");
  await user.type(screen.getByLabelText(m.opening.due), "2025-06-10");
  await user.type(screen.getByLabelText(m.opening.principal), "ten");
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: m.common.add }));
  expect(await screen.findByText(m.fields.decimal_parsing!)).toBeTruthy();
  await user.clear(screen.getByLabelText(m.opening.principal));
  await user.type(screen.getByLabelText(m.opening.principal), "10,000");
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: m.common.add }));
  expect(await screen.findByRole("cell", { name: "10,000.00" })).toBeTruthy();
  await user.click(screen.getByRole("button", { name: m.opening.save }));
  expect(await screen.findByText(m.fields.unknown_flat!)).toBeTruthy();
  expect(screen.getAllByRole("cell", { name: "13,450.00" })).toHaveLength(2);
  expect(screen.queryByRole("button", { name: m.opening.handIn })).toBeNull();
  await noFaults();
  const body = calls.find((call) => call.route.startsWith("PUT"))!.body as Schemas["OpeningInput"];
  expect([body.version, body.dues.length, body.dues[3]?.principal]).toEqual([0, 4, "10000"]);
});

test("the chart, an account and the funds", async () => {
  const { calls, user } = open(`/s/${GREEN}/accounts`, {
    ...BOOKS,
    [`POST ${at("/accounts")}`]: () => problem(409, "accounting.code_taken"),
    [`GET ${at("/accounts/account-2020/sub-ledgers")}`]: () => [200, {
      as_of: "2027-03-31", total: "-18000.00",
      items: [{ id: "party-1", kind: "party", name: "Eagle Eye Guards", balance: "-18000.00" }],
    }],
    [`GET ${at("/accounts/account-2020/ledger")}`]: () => [200, {
      account: accounts[2], since: "2026-04-01", until: "2027-03-31", opening: "0.00", debit: "0.00", credit: "18000.00",
      closing: "-18000.00", next_cursor: null,
      items: [{ line_id: "l", entry_id: "e", number: "JV/1", entry_date: "2026-04-01", narration: "Brought over",
        fund_name: "General", sub_ledger_name: "Eagle Eye Guards", debit: "0.00", credit: "18000.00", balance: "-18000.00" }],
    }],
  }, ACCOUNTANT); // prettier-ignore
  await user.click(await screen.findByRole("button", { name: m.chart.add }));
  await user.type(screen.getByLabelText(m.chart.code), "5030");
  await user.type(screen.getByLabelText(m.chart.name), "Lights");
  await user.click(screen.getByRole("button", { name: m.common.add }));
  expect(await screen.findByText(m.errors["accounting.code_taken"]!)).toBeTruthy();
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.common.cancel }));
  await user.click(screen.getByRole("link", { name: "Vendor payables" }));
  expect((await screen.findAllByText(/18,?000/)).length).toBeGreaterThan(0);
  expect(screen.getAllByTitle(m.ledger.credit).length).toBeGreaterThan(1);
  await user.click(await screen.findByRole("button", { name: "Eagle Eye Guards" }));
  await waitFor(() => expect(new URL(calls.at(-1)!.request.url).searchParams.get("sub_ledger_id")).toBe("party-1"));
  await noFaults();
  await user.click(screen.getByRole("link", { name: m.booksNav.funds }));
  expect(await screen.findByText(m.funds.noDeposits)).toBeTruthy();
  await noFaults();
});
