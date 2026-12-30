import type { Schemas } from "@hsp/api-client";
import { screen, waitFor, within } from "@testing-library/react";
import { deflateRawSync } from "node:zlib";
import { expect, test } from "vitest";

import { usualDay } from "../src/features/bank/compare";
import { readStatement } from "../src/features/bank/file";
import { m } from "../src/i18n";
import { at, GREEN, type Handler, noFaults, open, problem } from "./harness";

const READ = ["society.profile.read", "payments.statement.read", "payments.receipt.read", "accounting.journal.read"];
const ACCOUNTANT = [
  ...READ, "payments.statement.import", "payments.reconciliation.prepare", "payments.receipt.record",
  "society.structure.read", "billing.account.read",
]; // prettier-ignore
const TREASURER = [...READ, "payments.reconciliation.complete", "payments.deposit.confirm"];

const account = (more: Partial<Schemas["BankAccountView"]> = {}): Schemas["BankAccountView"] => ({
  id: "acc-1", version: 1, ledger_account_id: "1020", code: "1020", name: "Bank account", bank_name: "Example Bank",
  number_end: "0001", book_balance: "7000.00", bank_balance: "3382.00", since: "2026-04-01", until: "2026-04-30",
  lines_open: 2, items_open: 1, started: true, reconciled_until: null, waiting: null, ...more,
}); // prettier-ignore
const fit = (more: Partial<Schemas["SuggestionView"]> = {}): Schemas["SuggestionView"] => ({
  kind: "entry", on: "2026-04-05", text: "Bank transfer received", who: "A-101, Asha", reference: "412345678901", item_id: "item-1",
  payment_id: "pay-1", same_reference: true, same_name: true, clear: true, taken_by_me: false, ...more,
}); // prettier-ignore
const line = (id: string, more: Partial<Schemas["StatementLineView"]> = {}): Schemas["StatementLineView"] => ({
  id, on: "2026-04-06", amount: "3500.00", description: `UPI ${id}`, reference: null, balance: null, match: null,
  suggestions: [], voucher_id: null, ...more,
}); // prettier-ignore
const item: Schemas["BookItemView"] = {
  id: "item-1", on: "2026-04-05", amount: "3500.00", text: "Bank transfer received", who: "A-101, Asha", reference: "412345678901",
  number: "JV/1", entry_id: "entry-1", payment_id: "pay-1", cancels_with: null,
}; // prettier-ignore
const part = (total = "0.00", rows: Schemas["PartView"]["rows"] = []): Schemas["PartView"] => ({ rows, total });
const figures: Schemas["BankFiguresView"] = {
  as_of: "2026-04-30", book_balance: "7000.00", bank_balance: "3382.00", difference: "0.00", unexplained: 1, only_in: part(), not_paid: part(),
  not_received: part("3500.00", [{ on: "2026-04-30", text: "Bank transfer received", who: "A-102", reference: "9", amount: "3500.00", entry_id: "e" }]),
  only_out: part("118.00", [{ on: "2026-04-30", text: "Fee", who: null, reference: null, amount: "118.00", entry_id: null }]),
}; // prettier-ignore
const compared = (more: Partial<Schemas["ReconciliationView"]> = {}): Schemas["ReconciliationView"] => ({
  id: "rec-1", bank_account_id: "acc-1", as_of: "2026-04-30", status: "submitted", book_balance: "7000.00", bank_balance: "3382.00",
  note: "The fee is entered in May", reason: null, prepared_at: "2026-05-02T05:00:00Z", prepared_by: "Esha", prepared_by_me: false,
  completed_at: null, completed_by: null, figures, books_changed: false, ...more,
}); // prettier-ignore

const PAGE = `/s/${GREEN}/bank/acc-1`;
const base = (lines: Schemas["StatementLineView"][] = [], more = {}): Record<string, Handler> => ({
  [`GET ${at("/bank-accounts")}`]: () => [200, { items: [account(more)] }],
  [`GET ${at("/bank-accounts/acc-1")}`]: () => [200, account(more)],
  [`GET ${at("/bank-accounts/acc-1/statement-lines")}`]: () => [200, { items: lines, next_cursor: null }],
  [`GET ${at("/bank-accounts/acc-1/book-items")}`]: () => [200, { items: [item], total: 1 }],
  [`GET ${at("/accounts")}`]: () => [200, { items: [
    { id: "5150", code: "5150", name: "Bank charges", type: "expense", heading: false, active: true, control: null, money: null, parent_id: null },
  ] }],
  [`GET ${at("/receivable-accounts")}`]: () => [200, { items: [] }],
}); // prettier-ignore
const row = async (text: string) => within((await screen.findByText(text)).closest("li")!);
const dialog = () => within(screen.getByRole("dialog"));
const bodyOf = (calls: { route: string; body: unknown }[], route: string) => calls.find((one) => one.route === `POST ${at(route)}`)?.body;

test("clear suggestions are accepted together, and the others one by one", async () => {
  const lines = [line("one", { suggestions: [fit()] }), line("two", { suggestions: [fit({ item_id: "item-2", clear: false })] })];
  const { calls, user } = open(PAGE, {
    ...base(lines),
    [`POST ${at("/bank-accounts/acc-1/matches")}`]: () => [201, { matched: 1 }],
  }, ACCOUNTANT); // prettier-ignore
  const two = await row("UPI two");
  expect(two.getByText(m.bank.mayBe)).toBeTruthy();
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.bank.acceptAll(1) }));
  await waitFor(() =>
    expect(bodyOf(calls, "/bank-accounts/acc-1/matches")).toEqual({ matches: [{ line_ids: ["one"], item_ids: ["item-1"] }] }),
  );
});

test("several lines are one thing in the books, or cancel each other", async () => {
  let refused = true;
  const { calls, user } = open(PAGE, {
    ...base([line("one"), line("two", { amount: "-3500.00" })]),
    [`POST ${at("/bank-accounts/acc-1/matches")}`]: () => {
      if (!refused) return [201, { matched: 1 }];
      refused = false;
      return problem(409, "payments.sides_differ");
    },
  }, ACCOUNTANT); // prettier-ignore
  for (const [id, amount] of [["one", "₹3,500 in"], ["two", "₹3,500 out"]] as const) // prettier-ignore
    await user.click(await screen.findByRole("checkbox", { name: m.bank.tick(`UPI ${id}, ${amount}`) }));
  const bar = within(screen.getByRole("region", { name: m.bank.ticked(2) }));
  await user.click(bar.getByRole("button", { name: m.bank.find }));
  await user.click(await dialog().findByRole("checkbox"));
  await noFaults();
  await user.click(dialog().getByRole("button", { name: m.bank.sameMoney }));
  expect(await dialog().findByText(m.errors["payments.sides_differ"]!)).toBeTruthy();
  await user.click(dialog().getByRole("button", { name: m.common.cancel }));
  await user.click(bar.getByRole("button", { name: m.bank.cancelOut }));
  await waitFor(() => expect(screen.queryByRole("region")).toBeNull());
  expect(calls.filter((one) => one.route.endsWith("/matches")).map((one) => one.body)).toEqual([
    { matches: [{ line_ids: ["one", "two"], item_ids: ["item-1"] }] },
    { matches: [{ line_ids: ["one", "two"], item_ids: [] }] },
  ]);
});

test("money that nobody entered becomes a receipt, and a likely double is asked about", async () => {
  const { calls, user } = open(PAGE, {
    ...base([line("one")]),
    [`POST ${at("/statement-lines/one/receipt")}`]: async (request) =>
      (await request.clone().json()).not_the_same ? [201, {}] : problem(409, "payments.may_be_recorded"),
  }, ACCOUNTANT); // prettier-ignore
  await user.click((await row("UPI one")).getByRole("button", { name: m.bank.receipt }));
  await user.type(dialog().getByLabelText(m.receipts.payer), "Somebody");
  await user.click(dialog().getByRole("button", { name: m.bank.receiptGive }));
  await user.click(await dialog().findByRole("button", { name: m.bank.another }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(calls.filter((one) => one.route.endsWith("/receipt")).at(-1)!.body).toEqual({
    shares: [], payer: "Somebody", note: null, not_the_same: true,
  }); // prettier-ignore
});

test("a charge of the bank is prepared for the treasurer", async () => {
  const { calls, user } = open(PAGE, {
    ...base([line("fee", { amount: "-118.00" })]),
    [`POST ${at("/bank-accounts/acc-1/line-vouchers")}`]: () => [201, { matched: 1 }],
  }, ACCOUNTANT); // prettier-ignore
  const fee = await row("UPI fee");
  expect(fee.queryByRole("button", { name: m.bank.receipt })).toBeNull();
  await user.click(fee.getByRole("button", { name: m.bank.charge }));
  await user.selectOptions(await dialog().findByLabelText(m.bank.voucherAccount), await dialog().findByRole("option", { name: "5150 Bank charges" }));
  await user.click(dialog().getByRole("button", { name: m.bank.voucherMake }));
  await waitFor(() =>
    expect(bodyOf(calls, "/bank-accounts/acc-1/line-vouchers")).toEqual({
      line_ids: ["fee"], account_id: "5150", narration: m.bank.bankCharges,
    }), // prettier-ignore
  );
});

test("the treasurer confirms a cheque, but not one that they took", async () => {
  const cheque = (id: string, taken_by_me: boolean) =>
    line(id, { suggestions: [fit({ kind: "cheque", item_id: null, payment_id: `pay-${id}`, reference: "000123", taken_by_me })] });
  const { calls, user } = open(PAGE, {
    ...base([cheque("one", false), cheque("two", true)]),
    [`POST ${at("/statement-lines/one/clear-cheque")}`]: () => [200, {}],
  }, TREASURER); // prettier-ignore
  const two = await row("UPI two");
  expect(two.getByText(m.bank.clearedOther)).toBeTruthy();
  expect(two.queryByRole("button")).toBeNull();
  await user.click((await row("UPI one")).getByRole("button", { name: m.bank.cleared }));
  await waitFor(() => expect(bodyOf(calls, "/statement-lines/one/clear-cheque")).toEqual({ payment_id: "pay-one" }));
});

test("a match is taken back unless it is confirmed", async () => {
  const match = (id: string, locked: boolean) => line(id, { match: { id: `match-${id}`, how: "reference", locked, lines: [], items: [item] } });
  const { calls, user } = open(`${PAGE}?show=matched`, {
    ...base([match("one", false), match("two", true)]),
    [`POST ${at("/bank-matches/match-one/undo")}`]: () => [204, null],
  }, ACCOUNTANT); // prettier-ignore
  const two = await row("UPI two");
  expect(two.getByText(m.bank.locked)).toBeTruthy();
  expect(two.queryByRole("button")).toBeNull();
  await noFaults();
  await user.click((await row("UPI one")).getByRole("button"));
  await waitFor(() => expect(calls.some((one) => one.route.endsWith("/match-one/undo"))).toBe(true));
});

const checked = (more: Partial<Schemas["StatementCheck"]> = {}): Schemas["StatementCheck"] => ({
  titles: ["Wann", "Was", "Raus", "Rein"], layout: null, from_on: null, until_on: null, opening: null, closing: null,
  line_count: 0, new_count: 0, skipped: 0, lines: [], problems: [], ...more,
}); // prettier-ignore

test("a file with unknown columns is explained once, looked at and added", async () => {
  const layout = { day: "Wann", description: "Was", reference: null, money_out: "Raus", money_in: "Rein", amount: null, direction: null, balance: null };
  const answers = [
    checked({ problems: [{ code: "columns_unknown", row: null, detail: null }] }),
    checked({ layout, problems: [{ code: "balances_needed", row: null, detail: null }] }),
    checked({ layout, from_on: "2026-04-02", until_on: "2026-04-03", opening: "0.00", closing: "100.00", line_count: 2, new_count: 1,
      lines: [{ on: "2026-04-02", amount: "100.00", description: "In", reference: null, balance: null, known: true }] }),
  ]; // prettier-ignore
  const { calls, user } = open(`${PAGE}/import`, {
    ...base(),
    [`POST ${at("/bank-accounts/acc-1/statement-check")}`]: () => [200, answers.shift()],
    [`POST ${at("/bank-accounts/acc-1/statements")}`]: () => [201, { statement: { added: 1 }, matched: 1 }],
  }, ACCOUNTANT); // prettier-ignore
  const file = new File(["Wann;Was;Raus;Rein\r\n2/4/2026;In;;100\r\n"], "april.csv");
  await user.upload(await screen.findByLabelText(m.bankFile.choose), file);
  expect(await screen.findByText(m.bankFile.problem.columns_unknown!)).toBeTruthy();
  for (const name of ["day", "description", "money_out", "money_in"] as const)
    await user.selectOptions(screen.getByLabelText(m.bankFile.column[name]), layout[name]);
  await user.click(screen.getByRole("button", { name: m.bankFile.check }));
  await user.type(await screen.findByLabelText(m.bankFile.opening), "0");
  await user.type(screen.getByLabelText(m.bankFile.closingLabel), "1,00.00");
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.bankFile.check }));
  expect(await screen.findByText(m.bankFile.found(2, 1))).toBeTruthy();
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.bankFile.save }));
  expect(await screen.findByText(m.bankFile.doneMatched(1))).toBeTruthy();
  expect(bodyOf(calls, "/bank-accounts/acc-1/statements")).toMatchObject({
    file_name: "april.csv", layout, opening: "0", closing: "100.00", rows: [["Wann", "Was", "Raus", "Rein"], ["2/4/2026", "In", "", "100"]],
  }); // prettier-ignore
});

test("the start is explained by what was on the way", async () => {
  const start = (difference: string): Schemas["BankStartView"] => ({
    on: "2026-05-01", bank_balance: "10000.00", book_balance: "12700.00", on_the_way: "0.00", difference, items: [item],
  }); // prettier-ignore
  const { calls, user } = open(`${PAGE}/start`, {
    ...base([], { started: false }),
    [`POST ${at("/bank-accounts/acc-1/start-check")}`]: async (request) => {
      const { waiting, carried } = await request.clone().json();
      return [200, start(waiting.length && carried.length ? "0.00" : "-2700.00")];
    },
    [`POST ${at("/bank-accounts/acc-1/start")}`]: () => [204, null],
  }, ACCOUNTANT); // prettier-ignore
  await user.click(await screen.findByRole("checkbox"));
  await user.click(screen.getByRole("button", { name: m.bankStart.addCarried }));
  await user.type(screen.getByLabelText(m.bankStart.on), "2026-03-28");
  await user.type(screen.getByLabelText(m.bankStart.amount), "800");
  await user.type(screen.getByLabelText(m.bankStart.text), "Lift company");
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.bankStart.check }));
  expect(await screen.findByText(m.bankStart.equal)).toBeTruthy();
  await user.click(screen.getByRole("button", { name: m.bankStart.save }));
  await waitFor(() =>
    expect(bodyOf(calls, "/bank-accounts/acc-1/start")).toEqual({
      waiting: ["item-1"], carried: [{ on: "2026-03-28", amount: "-800", description: "Lift company", reference: null }],
    }), // prettier-ignore
  );
});

test("the accountant compares a day and says why something is open", async () => {
  const { calls, user } = open(`${PAGE}/compare`, {
    ...base(),
    [`GET ${at("/bank-accounts/acc-1/reconciliation")}`]: () => [200, figures],
    [`POST ${at("/bank-accounts/acc-1/reconciliations")}`]: () => [201, compared()],
    [`GET ${at("/reconciliations/rec-1")}`]: () => [200, compared({ prepared_by_me: true })],
  }, ACCOUNTANT); // prettier-ignore
  expect(await screen.findByText(m.bankCompare.unexplained(1))).toBeTruthy();
  await noFaults();
  await user.type(screen.getByLabelText(m.bankCompare.note), "Entered in May");
  await user.click(screen.getByRole("button", { name: m.bankCompare.handIn }));
  expect(await screen.findByRole("button", { name: m.bankCompare.takeBack })).toBeTruthy();
  expect(screen.queryByRole("button", { name: m.bankCompare.complete })).toBeNull();
  expect(bodyOf(calls, "/bank-accounts/acc-1/reconciliations")).toEqual({ as_of: "2026-04-30", note: "Entered in May" });
});

test("the treasurer confirms it or sends it back", async () => {
  const { calls, user } = open(`/s/${GREEN}/bank/comparisons/rec-1`, {
    ...base(),
    [`GET ${at("/reconciliations/rec-1")}`]: () => [200, compared()],
    [`POST ${at("/reconciliations/rec-1/return")}`]: () => [200, compared({ status: "returned" })],
    [`POST ${at("/reconciliations/rec-1/complete")}`]: () => problem(409, "payments.figures_changed"),
  }, TREASURER); // prettier-ignore
  await user.click(await screen.findByRole("button", { name: m.bankCompare.complete }));
  await user.click(dialog().getByRole("button", { name: m.bankCompare.complete }));
  expect(await dialog().findByText(m.errors["payments.figures_changed"]!)).toBeTruthy();
  await user.click(dialog().getByRole("button", { name: m.common.cancel }));
  await user.click(screen.getByRole("button", { name: m.bankCompare.sendBack }));
  await user.type(dialog().getByLabelText(m.common.reason), "The fee is missing");
  await user.click(dialog().getByRole("button", { name: m.bankCompare.sendBack }));
  await waitFor(() => expect(bodyOf(calls, "/reconciliations/rec-1/return")).toEqual({ reason: "The fee is missing" }));
});

test("the usual day is the end of the last whole month", () => {
  const day = (until: string, since = "2026-04-01", reconciled_until: string | null = null) => usualDay({ since, until, reconciled_until });
  expect(day("2026-04-30")).toBe("2026-04-30");
  expect(day("2026-06-12")).toBe("2026-05-31");
  expect(day("2027-01-05")).toBe("2026-12-31");
  // Nothing older than the start, and nothing that is confirmed.
  expect(day("2026-04-12")).toBe("2026-04-12");
  expect(day("2026-06-12", "2026-04-01", "2026-05-31")).toBe("2026-06-12");
});

// Files

/** A ZIP archive, as small as one can be. */
function archive(files: Record<string, string>): Blob {
  const bytes = (...parts: [number, number][]) => {
    const found = Buffer.alloc(parts.reduce((sum, [size]) => sum + size, 0));
    parts.reduce((place, [size, value]) => found.writeUIntLE(value, place, size), 0);
    return found;
  };
  const bodies: Buffer[] = [];
  const list: Buffer[] = [];
  let start = 0;
  for (const [name, text] of Object.entries(files)) {
    const packed = deflateRawSync(text);
    const local = bytes([4, 0x04034b50], [2, 20], [2, 0], [2, 8], [4, 0], [4, 0], [4, packed.length], [4, text.length], [2, name.length], [2, 0]);
    bodies.push(local, Buffer.from(name), packed);
    list.push(
      bytes([4, 0x02014b50], [2, 20], [2, 20], [2, 0], [2, 8], [4, 0], [4, 0], [4, packed.length], [4, text.length], [2, name.length],
        [2, 0], [2, 0], [2, 0], [2, 0], [4, 0], [4, start]),
      Buffer.from(name),
    ); // prettier-ignore
    start += local.length + name.length + packed.length;
  }
  const size = list.reduce((sum, one) => sum + one.length, 0);
  const count = Object.keys(files).length;
  const end = bytes([4, 0x06054b50], [2, 0], [2, 0], [2, count], [2, count], [4, size], [4, start], [2, 0]);
  return new Blob([Buffer.concat([...bodies, ...list, end])]);
}

test("an Excel workbook is read as text, with its days and exact amounts", async () => {
  const main = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"';
  const rels = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
  const file = archive({
    "xl/workbook.xml": `<workbook ${main} xmlns:r="${rels}"><sheets><sheet name="Old" state="hidden" r:id="r1"/><sheet name="S" r:id="r2"/></sheets></workbook>`,
    "xl/_rels/workbook.xml.rels": `<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r2" Target="/xl/worksheets/sheet2.xml"/></Relationships>`,
    "xl/styles.xml": `<styleSheet ${main}><numFmts><numFmt numFmtId="164" formatCode="dd\\-mmm\\-yy"/><numFmt numFmtId="165" formatCode="[Red]0.00"/></numFmts><cellXfs><xf numFmtId="0"/><xf numFmtId="164"/><xf numFmtId="165"/><xf numFmtId="14"/></cellXfs></styleSheet>`,
    "xl/sharedStrings.xml": `<sst ${main}><si><t>Date</t></si><si><r><t>UPI </t></r><r><t>&amp; more</t></r></si></sst>`,
    "xl/worksheets/sheet2.xml": `<worksheet ${main}><sheetData>
      <row r="2"><c r="A2" t="s"><v>0</v></c><c r="C2" t="inlineStr"><is><t>Amount</t></is></c></row>
      <row r="3"><c r="A3" s="1"><v>46114</v></c><c r="B3" t="s"><v>1</v></c><c r="C3" s="2" t="n"><v>1234.5599999999999</v></c><c r="D3"><v>4.12345678901E11</v></c></row>
      <row r="4"><c r="A4" s="3" t="n"><v>46115.5</v></c><c r="C4" t="str"><v>-5</v></c></row>
    </sheetData></worksheet>`,
  }); // prettier-ignore
  expect(await readStatement(file)).toEqual([
    [],
    ["Date", "", "Amount"],
    ["2026-04-02", "UPI & more", "1234.56", "412345678901"],
    ["2026-04-03", "", "-5"],
  ]);
});

test("a page of the web and text with tabs also call themselves Excel", async () => {
  const page = "<html><table><tr><th colspan=2>Bank</th></tr><tr><td>1/4/2026</td><td>5 &amp; 6</td></tr></table></html>";
  expect(await readStatement(new Blob([page]))).toEqual([["Bank", ""], ["1/4/2026", "5 & 6"]]);
  const text = "Example Bank, Pune\nDate\tText\tAmount\n1/4/2026\tA, B\t1,000.00\n\n";
  expect(await readStatement(new Blob([text]))).toEqual([["Example Bank, Pune"], ["Date", "Text", "Amount"], ["1/4/2026", "A, B", "1,000.00"]]);
});

test("a file that cannot be read says what to do", async () => {
  const why = async (...bytes: number[]) => readStatement(new Blob([new Uint8Array(bytes)])).catch((error: { why: string }) => error.why);
  expect(await why(0xd0, 0xcf, 0x11, 0xe0)).toBe("old_excel");
  expect(await why(0x25, 0x50, 0x44, 0x46)).toBe("pdf");
  expect(await why(0x50, 0x4b, 3, 4)).toBe("unreadable");
  expect(await why()).toBe("unreadable");
});
