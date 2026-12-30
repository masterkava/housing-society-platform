import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { m } from "../src/i18n";
import { at, GREEN, noFaults, open, problem } from "./harness";

const AUDITOR = [
  "society.profile.read",
  "society.structure.read",
  "accounting.journal.export",
  "accounting.journal.read",
  "accounting.period.read",
  "billing.account.read",
  "property.member.read",
];
const year = { id: "y-1", label: "2026-27", starts_on: "2026-04-01", ends_on: "2027-03-31", status: "open", periods: [] };
const years = { [`GET ${at("/financial-years")}`]: () => [200, { items: [year], requests: [] }] as [number, unknown] };

afterEach(() => vi.restoreAllMocks());

/** What the page saves: the name of each file. */
function watchDownloads() {
  const names: string[] = [];
  URL.createObjectURL = () => "blob:invented";
  URL.revokeObjectURL = () => undefined;
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    names.push(this.download);
  });
  return names;
}

test("the books are saved as one file or all together", async () => {
  const names = watchDownloads();
  const { calls, user } = open(`/s/${GREEN}/export`, { ...years, [`POST ${at("/book-exports")}`]: () => [200, "Entry"] }, AUDITOR);
  const from = await screen.findByLabelText(m.ledger.from);
  await waitFor(() => expect((from as HTMLInputElement).value).toBe("2026-04-01"));
  const until = screen.getByLabelText(m.ledger.to);
  await user.clear(until);
  await user.type(until, "2026-12-31");
  await user.click(screen.getByRole("button", { name: "Download Journal" }));
  await waitFor(() => expect(names).toEqual(["journal-2026-04-01-to-2026-12-31.csv"]));
  await user.click(screen.getByRole("button", { name: m.export.everything }));
  await waitFor(() => expect(names[1]).toBe("books-2026-04-01-to-2026-12-31.zip"));
  const sent = calls.filter((call) => call.request.method === "POST" && call.route.endsWith("/book-exports"));
  expect(sent.map((call) => call.body)).toEqual([
    { start: "2026-04-01", end: "2026-12-31", file: "journal" },
    { start: "2026-04-01", end: "2026-12-31", file: null },
  ]);
  await noFaults();
});

test("days that the books refuse are explained and nothing is saved", async () => {
  const names = watchDownloads();
  const wrong = { field: "body.start", code: "one_year", message: "Stay inside one year" };
  const { user } = open(`/s/${GREEN}/export`, { ...years, [`POST ${at("/book-exports")}`]: () => problem(422, "request.invalid", [wrong]) }, AUDITOR);
  await user.click(await screen.findByRole("button", { name: m.export.everything }));
  await waitFor(() => expect(screen.getByLabelText(m.ledger.from).getAttribute("aria-invalid")).toBe("true"));
  expect(names).toEqual([]);
});

test("only who may export sees the page in the menu", async () => {
  open(`/s/${GREEN}`, years, AUDITOR.filter((one) => one !== "accounting.journal.export"));
  await screen.findByRole("link", { name: m.booksNav.reports });
  expect(screen.queryByRole("link", { name: m.booksNav.export })).toBeNull();
});

const figures = (taxable: string, half: string, tax: string) => ({
  taxable, exempt: "0.00", central: half, state: half, integrated: "0.00", tax,
});

test("GST is shown by month and by document", async () => {
  open(
    `/s/${GREEN}/gst`,
    {
      ...years,
      [`GET ${at("/gst-charged")}`]: () => [
        200,
        {
          start: "2026-04-01",
          end: "2026-05-31",
          months: [
            { month: "2026-04-01", ...figures("8000.00", "720.00", "1440.00") },
            { month: "2026-05-01", ...figures("-4000.00", "-360.00", "-720.00") },
          ],
          documents: [
            { kind: "invoice", document_id: "i-1", number: "INV/1", on: "2026-04-01", flat: "A-101", party_name: "Asha", service_code: "9995", rate: "18", ...figures("8000.00", "720.00", "1440.00") },
            { kind: "credit_note", document_id: "n-1", number: "CN/1", on: "2026-05-20", flat: "A-101", party_name: "Asha", service_code: "9995", rate: "18", ...figures("-4000.00", "-360.00", "-720.00") },
          ],
          total: figures("4000.00", "360.00", "720.00"),
        },
      ],
    },
    AUDITOR,
  );
  const [months, documents] = await screen.findAllByRole("table");
  expect(within(months!).getByRole("row", { name: /April 2026/ }).textContent).toContain("1,440.00");
  expect(within(documents!).getByRole("link", { name: "INV/1" }).getAttribute("href")).toBe(`/s/${GREEN}/bills/i-1`);
  expect(within(documents!).getByRole("link", { name: "CN/1" }).getAttribute("href")).toBe(`/s/${GREEN}/notes/n-1`);
  within(documents!).getByRole("row", { name: /credit note/ });
  await noFaults();
});

const member = {
  id: "m-1", party: { id: "p-1", display_name: "Asha Kulkarni" }, member_class: "member", register_number: "7",
  holder_order: 1, since: "2015-06-01", until: null, end_reason: null, unit_id: "u-1", unit_label: "A-101",
};
const certificate = {
  id: "c-1", number: "12", shares: 10, first_share: 111, last_share: 120, since: "2015-06-01", until: null, ended_as: null,
  holders: [member.party, { id: "p-2", display_name: "Ravi Kulkarni" }],
};

test("the I register has a part for each member, with lines to fill in by hand", async () => {
  open(`/s/${GREEN}/member-registers`, { [`GET ${at("/member-register")}`]: () => [200, { items: [{ ...member, certificates: [certificate] }] }] }, AUDITOR);
  await screen.findByRole("heading", { name: "7. Asha Kulkarni" });
  const row = screen.getByRole("row", { name: /111 to 120/ });
  expect(row.textContent).toContain("Asha Kulkarni, Ravi Kulkarni");
  expect(screen.getByText(m.forms.nominee).nextElementSibling?.querySelector(".by-hand")).not.toBeNull();
  await noFaults();
});

test("the J register lists the members of the chosen day", async () => {
  const asked: (string | null)[] = [];
  const { user } = open(
    `/s/${GREEN}/member-registers?form=j`,
    {
      [`GET ${at("/member-list")}`]: (request) => {
        const as_of = new URL(request.url).searchParams.get("as_of");
        asked.push(as_of);
        return [200, { as_of, items: [member] }];
      },
    },
    AUDITOR,
  );
  expect((await screen.findByRole("row", { name: /Asha Kulkarni/ })).textContent).toContain("A-101");
  const day = screen.getByLabelText(m.ledger.asOf);
  await user.clear(day);
  await user.type(day, "2026-03-31");
  await user.click(screen.getByRole("button", { name: m.ledger.show }));
  await waitFor(() => expect(asked.at(-1)).toBe("2026-03-31"));
  await noFaults();
});

test("a role can have a last day", async () => {
  const { calls, user } = open(
    `/s/${GREEN}/access`,
    {
      [`GET ${at("/role-assignments")}`]: () => [200, { items: [], next_cursor: null }],
      [`GET ${at("/memberships")}`]: () => [200, { items: [{ id: "ms-1", display_name: "Gita", started_at: "2026-04-01T00:00:00Z", roles: [] }], next_cursor: null }],
      [`GET ${at("/roles")}`]: () => [200, { items: [{ role: "auditor", approved_by: ["chairman", "secretary"], for_one_building: false }] }],
      [`POST ${at("/role-assignments")}`]: () => [201, {}],
    },
    ["access.assignment.read", "access.assignment.create", "access.membership.read"],
  );
  await user.click(await screen.findByRole("button", { name: m.access.give }));
  await user.type(await screen.findByLabelText(m.access.until), "2099-05-31");
  await user.type(screen.getByLabelText(m.common.reason), "Audit of the year");
  await user.click(screen.getByRole("button", { name: m.common.propose }));
  await waitFor(() =>
    expect(calls.find((call) => call.request.method === "POST" && call.route.endsWith("/role-assignments"))?.body).toMatchObject({
      role: "auditor",
      valid_until: "2099-05-31T23:59:59+05:30",
    }),
  );
});
