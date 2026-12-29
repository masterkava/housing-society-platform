import { screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { parseCsv, readSheet, TEMPLATE } from "../src/features/csv";
import { m } from "../src/i18n";
import { at, GREEN, noFaults, open, problem } from "./harness";

const READ = ["society.structure.read", "people.party.read", "property.register.read"];
const HEAD = "Flat,Owner tenant or family,Name";

test("the example reads back as the rows the server takes", () => {
  const sheet = readSheet(TEMPLATE);
  expect([sheet.unknown, sheet.missing, sheet.rows.length]).toEqual([[], [], 5]);
  expect(sheet.rows[0]).toEqual({
    flat: "A-101",
    building: "Tower A",
    floor: "1",
    kind: "flat",
    part: "owner",
    name: "Asha Example",
    phone: "9000000001",
    email: "asha@example.com",
    since: "2019-03-12",
    share: "1/2",
    lives_here: true,
    member_class: "member",
    register_number: "1",
    holder_order: 1,
    certificate_number: "C-1",
    certificate_shares: 10,
  });
});

test("a file from a spreadsheet may have quotes, semicolons, empty lines and columns of its own", () => {
  expect(parseCsv('a,"b ""c"", d"\r\n"two\nlines",e')).toEqual([
    ["a", 'b "c", d'],
    ["two\nlines", "e"],
  ]);
  const sheet = readSheet("\uFEFFflat ;NAME;Remarks\n;;\nA-1;Asha;x\n");
  expect(sheet).toEqual({
    rows: [{ flat: "A-1", name: "Asha" }],
    // The empty line counts, because the spreadsheet counts it.
    lines: [3],
    unknown: ["Remarks"],
    missing: ["Owner tenant or family"],
  });
});

test("the lists are checked first, and an error names the line in the spreadsheet", async () => {
  let correct = false;
  const counts = {
    flats: 1, people: 1, owners: 1, members: 0, certificates: 0, let_flats: 0, owner_occupied_flats: 0,
    empty_flats: 1, new_buildings: ["Tower C"],
  };
  const { calls, user } = open(
    `/s/${GREEN}/import`,
    {
      [`POST ${at("/register-imports")}`]: async (request) => {
        const { dry_run } = (await request.json()) as { dry_run: boolean };
        return correct
          ? [200, { ...counts, saved: !dry_run }]
          : problem(422, "request.invalid", [
              { field: "body.rows.1.share", code: "shares_total", message: "x" },
              { field: "body.rows.0.phone", code: "phone_invalid", message: "x" },
            ]);
      },
    },
    [...READ, "property.register.import"],
  );
  const choose = async (text: string) =>
    user.upload(await screen.findByLabelText(m.import.choose), new File([text], "list.csv", { type: "text/csv" }));
  await choose(`${HEAD}\n\nA-1,Owner,Asha\nA-1,Owner,Bimal`);
  await user.click(await screen.findByRole("button", { name: m.import.check }));
  const rows = within(await screen.findByRole("table")).getAllByRole("row");
  expect(rows.map((row) => [...(row as HTMLTableRowElement).cells].map((cell) => cell.textContent)).slice(1)).toEqual([
    ["3", "A-1, Asha", "Mobile number", m.fields.phone_invalid],
    ["4", "A-1, Bimal", "Share", m.fields.shares_total],
  ]);
  await noFaults();
  // Nothing can be saved before a corrected file was checked.
  expect(screen.queryByRole("button", { name: m.import.save })).toBeNull();
  correct = true;
  await choose(`${HEAD}\nA-1,Owner,Asha`);
  await user.click(await screen.findByRole("button", { name: m.import.check }));
  await user.click(await screen.findByRole("button", { name: m.import.save }));
  expect(await screen.findByText(m.import.saved)).toBeTruthy();
  const sent = calls.filter((call) => call.route.startsWith("POST /societies"));
  expect(sent.map((call) => (call.body as { dry_run: boolean }).dry_run)).toEqual([true, true, false]);
  expect(new Set(sent.map((call) => call.request.headers.get("Idempotency-Key"))).size).toBe(3);
});

const application = {
  id: "app", unit_id: "u1", unit_label: "A-104", tenant: "Lata Mohan", status: "under_verification",
  starts_on: "2026-12-30", ends_on: "2027-11-30", updated_at: "2026-12-29T10:00:00Z", version: 3, kind: "let",
  agreement: null, children_count: 1, confirmed_at: "2026-12-29T10:00:00Z", confirmation_document: null, moved_in_on: null,
  people: [{ name: "Lata Mohan", relationship: "other", contact_hints: ["ending in 3333"] }],
  checks: [{ kind: "identity", state: "done", note: null, updated_at: "2026-12-29T10:00:00Z" }],
  steps: [{ status: "submitted", reason: null, at: "2026-12-29T10:00:00Z" }],
};
const TENANT = `/s/${GREEN}/tenants/app`;
const DECIDES = [...READ, "residency.application.read", "residency.application.process", "residency.application.approve"];

test("a tenant is approved only after every check", async () => {
  let checks = [{ ...application.checks[0]!, state: "pending" }];
  const { calls, user } = open(
    TENANT,
    {
      [`GET ${at("/tenant-applications/app")}`]: () => [200, { ...application, checks }],
      [`PUT ${at("/tenant-applications/app/checks")}`]: () => {
        checks = [{ ...checks[0]!, state: "done" }];
        return [200, application];
      },
      [`POST ${at("/tenant-applications/app/approve")}`]: () => problem(409, "residency.owner_changed"),
    },
    DECIDES,
  );
  await screen.findByRole("heading", { name: m.tenants.checks });
  expect(screen.queryByRole("button", { name: m.common.agree })).toBeNull();
  await noFaults();
  await user.click(screen.getByRole("button", { name: `${m.common.change} ${m.tenants.check.identity}` }));
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: m.common.save }));
  await user.click(await screen.findByRole("button", { name: m.common.agree }));
  const dialog = within(await screen.findByRole("dialog"));
  await user.type(dialog.getByLabelText(m.common.reason), "All seen");
  await user.click(dialog.getByRole("button", { name: m.common.save }));
  expect(await dialog.findByText(m.errors["residency.owner_changed"]!)).toBeTruthy();
  expect(calls.find((call) => call.route.startsWith("PUT"))!.body).toEqual({
    kind: "identity",
    state: "done",
    note: null,
  });
});

test("whoever may only read an application gets no steps", async () => {
  open(TENANT, { [`GET ${at("/tenant-applications/app")}`]: () => [200, application] }, [
    ...READ,
    "residency.application.read",
  ]);
  await screen.findByRole("heading", { name: m.tenants.checks });
  expect(within(screen.getByRole("main")).queryAllByRole("button")).toEqual([]);
});

const holding = (id: string, office: string, proposed_by_me: boolean) => ({
  id, term_id: "t", party_id: "p", display_name: `Person ${id}`, signs_in: true, office, kind: "elected",
  status: "proposed", since: "2026-12-01", until: null, reason: "Result", end_reason: null, proposed_by_me,
});

test("a proposal is decided by somebody else, and by the chairman unless it is a new chairman", async () => {
  const register = {
    terms: [{ id: "t", version: 1, starts_on: "2026-04-01", planned_end: null, basis: "election", document: null }],
    holdings: [holding("one", "chairman", false), holding("two", "secretary", false), holding("three", "chairman", true)],
  };
  open(`/s/${GREEN}/committee`, { [`GET ${at("/office-holdings")}`]: () => [200, register] }, [
    ...READ,
    "committee.holding.read",
    "committee.holding.approve",
  ]);
  const items = await screen.findAllByRole("listitem");
  const mayDecide = (name: string) =>
    within(items.find((item) => item.textContent!.includes(name))!).queryByRole("button", { name: m.common.agree });
  expect(mayDecide("Person one")).toBeTruthy();
  expect(mayDecide("Person two")).toBeNull();
  expect(mayDecide("Person three")).toBeNull();
  await noFaults();
});

test("parking places are added in a row, and one is given to a flat", async () => {
  const slot = { id: "s1", label: "P-1", kind: "covered", node_id: null, unit_id: null, unit_label: null, since: null, until: null };
  const { calls, user } = open(
    `/s/${GREEN}/parking`,
    {
      [`GET ${at("/parking-slots")}`]: () => [200, { items: [slot] }],
      [`POST ${at("/parking-slots")}`]: () => [201, { items: [] }],
      [`POST ${at("/parking-slots/s1/allot")}`]: () => [204, null],
    },
    [...READ, "property.parking.manage"],
  );
  await user.click(await screen.findByRole("button", { name: m.parking.add }));
  let dialog = within(screen.getByRole("dialog"));
  await user.type(dialog.getByLabelText(m.addFlats.prefix), "B-");
  await user.clear(dialog.getByLabelText(m.parking.to));
  await user.type(dialog.getByLabelText(m.parking.to), "2");
  await user.click(dialog.getByRole("button", { name: m.common.add }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  await user.click(screen.getByRole("button", { name: m.parking.allot }));
  dialog = within(screen.getByRole("dialog"));
  await user.type(dialog.getByLabelText(m.unitPicker.flat), "A-1");
  await user.click(await dialog.findByRole("button", { name: "A-101" }));
  await noFaults();
  await user.click(dialog.getByRole("button", { name: m.parking.allot }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  const [added, given] = calls.filter((call) => call.route.startsWith("POST /societies")).map((call) => call.body);
  expect(added).toEqual({
    items: ["B-1", "B-2"].map((label) => ({ label, kind: "covered", node_id: null })),
  });
  expect(given).toMatchObject({ unit_id: "unit-A-101" });
});

test("access shows who has which role, and ending it needs a reason", async () => {
  const { calls, user } = open(
    `/s/${GREEN}/access`,
    {
      [`GET ${at("/memberships")}`]: () => [
        200,
        { items: [{ id: "m1", display_name: "Chitra", started_at: "2026-01-01T00:00:00Z" }], next_cursor: null },
      ],
      [`GET ${at("/invitations")}`]: () => [200, { items: [], next_cursor: null }],
      [`GET ${at("/role-assignments")}`]: () => [200, { items: [], next_cursor: null }],
      [`POST ${at("/memberships/m1/end")}`]: () => [204, null],
    },
    [
      ...READ,
      "access.membership.read",
      "access.invitation.read",
      "access.assignment.read",
      "access.membership.cancel",
    ],
  );
  await user.click(await screen.findByRole("button", { name: m.access.endOne("Chitra") }));
  await noFaults();
  await user.type(screen.getByLabelText(m.common.reason), "Left the society");
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: m.access.endAccess }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(calls.find((call) => call.route.startsWith("POST /societies"))!.body).toEqual({ reason: "Left the society" });
});
