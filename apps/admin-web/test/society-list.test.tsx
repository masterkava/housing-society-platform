import { readFileSync } from "node:fs";

import { screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { type CellTable, readTables } from "../src/features/cells";
import { parseCsv } from "../src/features/csv";
import { areaKindOf, inMetres, meaningOf } from "../src/features/society-list/columns";
import { PEOPLE_TEMPLATE } from "../src/features/society-list/example";
import { asAmount, asDay, likelyTable, missingIn, type Plan, planFor, readList } from "../src/features/society-list/read";
import { m } from "../src/i18n";
import { at, GREEN, noFaults, open, problem } from "./harness";

const READ = ["society.structure.read", "people.party.read", "property.register.read", "property.register.import"];

function read(text: string, plan: Partial<Plan> = {}, name = "") {
  const table: CellTable = { name, rows: parseCsv(text) };
  return readList(table, { ...planFor(table.rows), ...plan });
}
const rowsOf = (text: string, plan: Partial<Plan> = {}, name = "") => read(text, plan, name).lines.map(({ row }) => row);

test("a file from a spreadsheet may have quotes, semicolons and line breaks", () => {
  expect(parseCsv('a,"b ""c"", d"\r\n"two\nlines",e')).toEqual([
    ["a", 'b "c", d'],
    ["two\nlines", "e"],
  ]);
  const { lines } = read("\uFEFFflat ;NAME;Remarks\n;;\nA-1;Asha;x\n");
  // The empty line counts, because the spreadsheet counts it.
  expect(lines).toEqual([{ id: "3.0", number: 3, row: { flat: "A-1", part: "owner", name: "Asha", lives_here: true } }]);
});

test("the example with a line for each person reads back as the rows the server takes", () => {
  const rows = rowsOf(PEOPLE_TEMPLATE);
  expect(rows.length).toBe(5);
  expect(rows[0]).toEqual({
    flat: "A-101", building: "Tower A", floor: "1", kind: "flat", part: "owner", name: "Asha Example",
    phone: "9000000001", email: "asha@example.com", since: "2019-03-12", share: "1/2", lives_here: true,
    member_class: "member", register_number: "1", holder_order: 1, certificate_number: "C-1", certificate_shares: 10,
  }); // prettier-ignore
  expect(rows.map((row) => row.part)).toEqual(["owner", "owner", "owner", "tenant", "family"]);
});

test("the Excel example has every column understood", async () => {
  const tables = await readTables(new Blob([readFileSync("public/society-list-example.xlsx")]));
  expect(tables.map(({ name }) => name)).toEqual(["Flats", "How to fill it in"]);
  expect(likelyTable(tables)).toBe(0);
  const plan = planFor(tables[0]!.rows);
  expect(plan.meanings.every(Boolean)).toBe(true);
  expect([plan.areaKind, plan.metres]).toEqual(["carpet", false]);
  const { lines, facts, skipped } = readList(tables[0]!, plan);
  expect(lines.map(({ row }) => [row.flat, row.part, row.name])).toEqual([
    ["A-101", "owner", "Asha Example"],
    ["A-101", "owner", "Bimal Example"],
    ["A-102", "owner", "Chitra Example"],
    ["A-102", "tenant", "Devan Example"],
    ["A-201", "owner", "Esha Example"],
    ["B-101", "owner", "Farhan Example"],
  ]);
  expect(lines[0]!.row).toEqual({
    flat: "A-101", building: "A", floor: "1", part: "owner", name: "Asha Example", phone: "9000000001",
    email: "asha@example.com", since: "2019-03-12", lives_here: true, register_number: "1", certificate_number: "C-1",
    certificate_shares: 10, area: "612", arrears: "12500", arrears_interest: "850", arrears_since: "2025-10-10",
  }); // prettier-ignore
  expect(lines[4]!.row.advance).toBe("3000");
  expect(lines[5]!.row.lives_here).toBe(false);
  expect([facts.unsaid, facts.letWithoutTenant, skipped]).toEqual([0, [], []]);
});

test.each([
  ["Flat No.", "flat"], ["Unit", "flat"], ["Wing/Flat No", "flat"], ["Wing", "building"], ["Bldg. Name", "name"],
  ["Area Sq.Ft", "area"], ["Super Built-up Area (sqft)", "area"], ["Owner/Tenant Name", "name"], ["Owner/Tenant", "part"],
  ["Name of Member", "name"], ["Flat Owner", "name"], ["Co-Owner Name", "co_owner"], ["2nd Owner", "co_owner"],
  ["Contact No", "phone"], ["Tenant Contact", "tenant_phone"], ["Tenant Name", "tenant_name"], ["E-mail ID", "email"],
  ["Opening Arrears", "arrears"], ["Outstanding as on 31.03.2026", "arrears"], ["Interest on dues", "arrears_interest"],
  ["Dues since", "arrears_since"], ["Membership No", "register_number"], ["Share Certificate No.", "certificate_number"], ["Share Cert. No", "certificate_number"],
  ["No. of shares", "certificate_shares"], ["Flat Type", "kind"], ["Self occupied / Rented", "lives_here"],
  ["Sr. No.", null], ["Vehicle No", null], ["PAN", null], ["Remarks", null], ["", null],
])("the title %s is understood", (title, meaning) => {
  // "Bldg. Name" is wrong and stays a guess: a person sees it and corrects it.
  expect(meaningOf(title)).toBe(meaning);
}); // prettier-ignore

test("an untidy list is understood as far as it is certain", () => {
  const list = [
    "Example Society Ltd,,,,,,",
    "List of members as on 31/03/2026,,,,,,",
    "Sr,Flat No,Member Name,Mobile,Occupancy,Area (Sq. Mtr.),Outstanding",
    "A WING,,,,,,",
    '1,101,Asha Example & Bimal Example,"98200 00001 / 9000000002",Self,50,"₹ 12,500.50 Dr"',
    '2,102,Mr. & Mrs. Example,9000000003,Rented,60 sq m,"(1,000)"',
    "3,103,Example & Sons,,Vacant,,-",
    "B WING,,,,,,",
    "4,101,Chitra Example,,,,0",
    ",,Devan Example,,,,",
    "5,102,,,,,",
    ",Total,,,,,\"13,500.50\"",
    ",Prepared by the office,,,,,",
  ].join("\n");
  const { lines, facts, skipped } = read(list);
  expect(lines.map(({ number, row }) => [number, row.flat, row.building, row.name])).toEqual([
    [5, "A-101", "A WING", "Asha Example"],
    [5, "A-101", "A WING", "Bimal Example"],
    [6, "A-102", "A WING", "Mr. & Mrs. Example"],
    [7, "A-103", "A WING", "Example & Sons"],
    [9, "B-101", "B WING", "Chitra Example"],
    // Merged cells: the second owner stands below the first.
    [10, "B-101", "B WING", "Devan Example"],
    // A flat without a name stays, so that the server asks for its owner.
    [11, "B-102", "B WING", undefined],
  ]);
  expect(lines[0]!.row).toMatchObject({ phone: "98200 00001", area: "538.2", arrears: "12500.50", lives_here: true });
  expect(lines[2]!.row).toMatchObject({ advance: "1000", lives_here: false });
  expect(lines[3]!.row.arrears).toBeUndefined();
  expect(skipped).toEqual([12, 13]);
  expect(facts).toEqual({
    wing: ["A-101", "101"], joined: ["Asha Example & Bimal Example"], unsaid: 2, letWithoutTenant: ["A-102"],
    secondNumbers: [5], minus: 1, withoutShares: 0,
  }); // prettier-ignore
});

test("what the list leaves open follows the answers", () => {
  const list = "Wing,Flat,Name\nA,101,Asha & Bimal\nB,101,Chitra";
  expect(rowsOf(list, { withWing: false, splitNames: false, ownerLivesThere: false })).toEqual([
    { flat: "101", building: "A", part: "owner", name: "Asha & Bimal" },
    { flat: "101", building: "B", part: "owner", name: "Chitra" },
  ]);
  // A wing in the number already is not written twice, and a long name is no prefix.
  expect(rowsOf("Wing,Flat,Name\nA,A-101,Asha\nB,b/102,Bimal").map((row) => row.flat)).toEqual(["A-101", "b/102"]);
  expect(rowsOf("Building,Flat,Name\nSunrise,101,Asha").map((row) => row.flat)).toEqual(["101"]);
  // One sheet for each wing.
  expect(rowsOf("Flat,Name\n101,Asha", {}, "C Wing")[0]).toMatchObject({ flat: "C-101", building: "C Wing" });
});

test("a certificate without its number of shares is left out and said", () => {
  const { lines, facts } = read("Flat,Name,Member No,Share Cert. No\n101,Asha,1,SC-1");
  expect([lines[0]!.row.certificate_number, lines[0]!.row.register_number, facts.withoutShares]).toEqual([undefined, "1", 1]);
});

test("amounts and days are read as Indians write them, and never rounded", () => {
  const amounts = ["1,25,000.00", "₹500/-", "Rs. 20", "-75.5", "75 Cr", "75 Dr", "nil", "0.00", "5.125", "see note", "12-15"];
  expect(amounts.map(asAmount).map(({ text, minus }) => (minus ? `minus ${text}` : text))).toEqual([
    "125000.00", "500", "20", "minus 75.5", "minus 75", "75", "", "", "5.125", "see note", "12-15",
  ]); // prettier-ignore
  const days = ["3/12/2019", "03-Dec-2019", "3 December 19", "1.4.98", "2019-12-03", "2019"];
  expect(days.map(asDay)).toEqual(["2019-12-03", "2019-12-03", "2019-12-03", "1998-04-01", "2019-12-03", "2019"]);
  expect([areaKindOf("Carpet"), areaKindOf("BUA Built up"), areaKindOf("Area")]).toEqual(["carpet", "built_up", null]);
  expect([inMetres("Area sq.m."), inMetres("Area sq.ft")]).toEqual([true, false]);
});

test("a list without known titles asks for them", () => {
  const plan = planFor(parseCsv("X,Y\n101,Asha"));
  expect([plan.head, missingIn(plan)]).toEqual([0, ["flat", "name"]]);
});

// The page

const counts = {
  flats: 1, people: 1, owners: 1, members: 0, certificates: 0, let_flats: 0, owner_occupied_flats: 1, empty_flats: 0,
  areas: 0, flats_owing: 1, owed: "12500.50", interest_owed: "0.00", flats_in_advance: 0, paid_in_advance: "0.00", new_buildings: ["A"],
}; // prettier-ignore
type Sent = { dry_run: boolean; area_kind: string | null; rows: Record<string, unknown>[] };

function start(answer: (sent: Sent) => ReturnType<typeof problem>, more: string[] = []) {
  const page = open(
    `/s/${GREEN}/import`,
    { [`POST ${at("/register-imports")}`]: async (request) => answer((await request.json()) as Sent) },
    [...READ, ...more],
  );
  const choose = async (text: string) =>
    page.user.upload(await screen.findByLabelText(m.import.choose), new File([text], "list.csv", { type: "text/csv" }));
  const sent = () => page.calls.filter((call) => call.route.startsWith("POST /societies"));
  return { ...page, choose, sent };
}

test("a list is checked by itself, and saved with one press", async () => {
  const { choose, sent, user } = start(({ dry_run }) => [200, { ...counts, saved: !dry_run }]);
  await choose("Flat,Name,Arrears\nA-1,Asha,12500.50");
  expect(await screen.findByText("₹12,500.50", { selector: "dd" })).toBeTruthy();
  await noFaults();
  await user.click(await screen.findByRole("button", { name: m.import.save }));
  expect(await screen.findByText(m.import.saved)).toBeTruthy();
  expect(screen.getByText(m.import.duesWait)).toBeTruthy();
  // Whoever brings the list in does not see the books.
  expect(screen.queryByRole("link", { name: m.import.toOpening })).toBeNull();
  const [check, save] = sent().map((call) => call.body as Sent);
  expect([check!.dry_run, save!.dry_run, sent().length]).toEqual([true, false, 2]);
  expect(save!.rows).toEqual(check!.rows);
  expect(new Set(sent().map((call) => call.request.headers.get("Idempotency-Key"))).size).toBe(2);
});

test("an error names the line in the spreadsheet and is corrected on the page", async () => {
  const { choose, sent, user } = start(({ dry_run, rows }) => {
    const errors = rows.flatMap((row, place) => [
      ...(row.phone === "123" ? [{ field: `body.rows.${place}.phone`, code: "phone_invalid", message: "x" }] : []),
      ...(row.flat === "A-2" ? [{ field: `body.rows.${place}.flat`, code: "flat_has_records", message: "x" }] : []),
    ]);
    return errors.length ? problem(422, "request.invalid", errors) : [200, { ...counts, saved: !dry_run }];
  });
  await choose("Flat,Name,Mobile\n\nA-1,Asha,123\nA-2,Bimal,");
  const phone = await screen.findByLabelText(m.import.correctionFor(m.import.column.phone, 3));
  const row = phone.closest("tr")!;
  expect(within(row).getByText(m.fields.phone_invalid!)).toBeTruthy();
  expect(screen.queryByRole("button", { name: m.import.save })).toBeNull();
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.import.leaveOutFilled(1) }));
  await waitFor(() => expect(sent().length).toBe(2));
  await user.clear(await screen.findByLabelText(m.import.correctionFor(m.import.column.phone, 3)));
  await user.type(screen.getByLabelText(m.import.correctionFor(m.import.column.phone, 3)), "9000000001");
  await user.click(screen.getByRole("button", { name: m.import.checkAgain }));
  expect(await screen.findByRole("button", { name: m.import.save })).toBeTruthy();
  expect((sent().at(-1)!.body as Sent).rows).toEqual([
    { flat: "A-1", part: "owner", name: "Asha", phone: "9000000001", lives_here: true },
  ]);
  await user.click(screen.getByRole("button", { name: m.import.putBack }));
  await waitFor(() => expect((sent().at(-1)!.body as Sent).rows.length).toBe(2));
});

test("nothing is sent before the needed columns and the kind of area are known", async () => {
  const { choose, sent, user } = start(({ dry_run }) => [200, { ...counts, saved: !dry_run }]);
  await choose("Code,Who,Area\nA-1,Asha,600");
  expect(await screen.findByText(m.import.columnsNeeded(`${m.import.column.flat}, ${m.import.column.name}`))).toBeTruthy();
  await user.selectOptions(screen.getByLabelText(m.import.meaningOf("Code")), "flat");
  await user.selectOptions(screen.getByLabelText(m.import.meaningOf("Who")), "name");
  await noFaults();
  expect(sent()).toEqual([]);
  await user.selectOptions(await screen.findByLabelText(m.import.areaKind), "carpet");
  await screen.findByRole("button", { name: m.import.save });
  expect(sent().map((call) => call.body)).toEqual([
    { dry_run: true, area_kind: "carpet", rows: [{ flat: "A-1", part: "owner", name: "Asha", area: "600", lives_here: true }] },
  ]);
});

test("a file that is no list says what to do", async () => {
  const { choose } = start(() => [200, counts]);
  await choose("%PDF-1.7");
  expect(await screen.findByText(m.import.broken.pdf)).toBeTruthy();
});
