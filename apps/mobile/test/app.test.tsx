import { screen, waitFor, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { Complaints } from "../src/features/complaints/list";
import { NewComplaint } from "../src/features/complaints/new";
import { OneComplaint } from "../src/features/complaints/one";
import { ContractNews } from "../src/features/contract-news";
import { Documents } from "../src/features/documents";
import { Dues, OneBill, OneReceipt, Statement } from "../src/features/dues";
import { Homes } from "../src/features/home";
import { NewTenant, OneApplication } from "../src/features/letting";
import { Me } from "../src/features/me";
import { Notices, OneNotice } from "../src/features/notices";
import { Societies } from "../src/features/societies";
import { Society } from "../src/features/society";
import { m } from "../src/i18n";
import { apiAddress } from "../src/services/address";
import { type Handler, at, LAKE, noFaults, open, openSheet, problem, tokens, type Answer } from "./harness";
import { photosToPick, went } from "./setup";

const asha = { id: "asha", display_name: "Asha Rao", occupant_id: "o1", relationship: "primary", since: null, until: null, is_me: true };
const bimal = { ...asha, id: "bimal", display_name: "Bimal Rao", occupant_id: "o2", relationship: "spouse", is_me: false };
const household = {
  id: "occ", kind: "owner", household: 1, primary: asha, children_count: 1, since: "2020-01-01", until: null,
  end_reason: null, lease: null, occupants: [asha, bimal],
  vehicles: [{ id: "v1", kind: "car", registration_number: "MH12AB1234", until: null }], delegations: [],
};
const home = {
  unit_id: "u1", unit_label: "A-902", building: "Tower A", floor_label: "9", acting_for: null, ownership: null,
  household, let_to: null, parking: ["P-1"], may_as_owner: [],
  may_at_home: ["property.household.manage", "property.vehicle.manage", "property.delegation.manage"],
};
const owned = {
  ...home, unit_id: "u2", unit_label: "B-104", household: null, parking: [], may_at_home: [],
  may_as_owner: ["residency.application.create", "residency.application.confirm"],
  ownership: { since: "2020-01-01", owners: [{ id: "asha", display_name: "Asha Rao", numerator: 1, denominator: 3 }] },
};
const homes = (...items: unknown[]): Record<string, Handler> => ({ [`GET ${at("/homes")}`]: () => [200, { items }] });

test("signing in keeps the refresh token and opens the app", async () => {
  const { sent, kept, user } = open(
    <Societies open={() => {}} />,
    {
      "POST /auth/codes": () => [202, { challenge_id: "challenge" }],
      "POST /auth/code-sign-ins": () => [200, tokens("first")],
    },
    null,
  );
  await user.type(await screen.findByLabelText(m.signIn.contact), "98200 12345");
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.signIn.send }));
  await user.type(await screen.findByLabelText(m.signIn.code), "123456");
  await user.click(screen.getByRole("button", { name: m.signIn.enter }));
  expect(await screen.findByRole("link", { name: "Lake View" })).toBeTruthy();
  expect(sent("POST /auth/codes")).toEqual([{ kind: "phone", value: "98200 12345" }]);
  expect(sent("POST /auth/code-sign-ins")).toMatchObject([{ client: "mobile" }]);
  expect(kept()).toBe("first");
});

test("an ended session goes back to the sign-in and shows nothing of the last person", async () => {
  open(<Homes />, { [`GET ${at("/homes")}`]: () => problem(401, "auth.not_signed_in") });
  expect(await screen.findByText(m.signIn.expired)).toBeTruthy();
  expect(screen.queryByText("Lake View")).toBeNull();
});

test("the home comes before the flats that somebody only owns", async () => {
  open(<Homes />, homes(owned, home));
  await screen.findByRole("heading", { name: "A-902" });
  const flats = screen.getAllByRole("heading", { level: 1 }).map((heading) => heading.textContent);
  expect(flats).toEqual(["A-902", "B-104"]);
  for (const text of ["Bimal Rao", m.home.children(1), "MH12AB1234", "P-1", "1/3"])
    expect(screen.getByText(text)).toBeTruthy();
  await noFaults();
});

test("whoever may not manage a home sees no way to change it", async () => {
  open(<Homes />, homes({ ...home, may_at_home: [] }));
  await screen.findByText("Bimal Rao");
  expect(screen.queryAllByRole("button")).toEqual([]);
});

test("an adult is added, and a wrong number is explained", async () => {
  const { sent, user } = open(<Homes />, {
    ...homes(home),
    [`POST ${at("/occupancies/occ/occupants")}`]: () =>
      problem(422, "request.invalid", [{ field: "body.phone", code: "phone_invalid", message: "x" }]),
  });
  await user.click(await screen.findByRole("button", { name: m.home.addPerson }));
  const sheet = await openSheet();
  await user.type(sheet.getByLabelText(m.home.name), "Chitra Rao");
  await user.type(sheet.getByLabelText(m.home.phone), "12");
  await user.click(sheet.getByRole("radio", { name: m.relationship.parent }));
  await user.click(sheet.getByRole("button", { name: m.common.add }));
  expect(await sheet.findByText(m.fields.phone_invalid!)).toBeTruthy();
  expect(sent(`POST ${at("/occupancies/occ/occupants")}`)).toEqual([
    { display_name: "Chitra Rao", phone: "12", relationship: "parent" },
  ]);
});

test("a permission is given to somebody in the home", async () => {
  const { sent, user } = open(<Homes />, {
    ...homes(home),
    [`POST ${at("/occupancies/occ/delegations")}`]: () => [201, household],
  });
  await user.click(await screen.findByRole("button", { name: m.home.trustAdd }));
  const sheet = await openSheet();
  // Nobody gives a permission to themselves.
  expect(sheet.queryByRole("radio", { name: "Asha Rao" })).toBeNull();
  await user.click(sheet.getByRole("radio", { name: m.power.manage_vehicles }));
  await user.click(sheet.getByRole("button", { name: m.common.save }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(sent(`POST ${at("/occupancies/occ/delegations")}`)).toEqual([
    { party_id: "bimal", power: "manage_vehicles" },
  ]);
});

const application = {
  id: "app", unit_id: "u2", unit_label: "B-104", tenant: "Lata Mohan", status: "submitted", starts_on: "2027-01-01",
  ends_on: "2027-11-30", updated_at: "2026-12-29T10:00:00Z", version: 1, kind: "let", agreement: null, children_count: 0,
  people: [{ name: "Lata Mohan", relationship: "other", contact_hints: ["ending in 3333"] }], confirmed_at: null,
  confirmation_document: null, moved_in_on: null, checks: [],
  steps: [{ status: "submitted", reason: null, at: "2026-12-29T10:00:00Z" }],
};

test("an owner proposes a tenant with dates as they are written in India", async () => {
  const { sent, user } = open(<NewTenant unitId="u2" />, {
    [`POST ${at("/units/u2/tenant-applications")}`]: () => [201, application],
  });
  const from = await screen.findByLabelText(m.letting.from);
  await user.clear(from);
  await user.type(from, "01012027");
  expect((from as HTMLInputElement).value).toBe("01/01/2027");
  await user.type(screen.getByLabelText(m.letting.to), "30/11/2027");
  await user.type(screen.getByLabelText(m.home.name), "Lata Mohan");
  await user.type(screen.getByLabelText(m.home.phone), "9000033333");
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.letting.send }));
  await waitFor(() => expect(went).toHaveLength(1));
  expect(went[0]).toMatchObject({ params: { applicationId: "app" } });
  expect(sent(`POST ${at("/units/u2/tenant-applications")}`)).toMatchObject([
    {
      starts_on: "2027-01-01",
      ends_on: "2027-11-30",
      hand_in: true,
      people: [{ name: "Lata Mohan", phone: "9000033333", email: null }],
    },
  ]);
});

test("only an owner with that right is asked to agree to a tenant", async () => {
  const routes = { [`GET ${at("/tenant-applications/app")}`]: (): Answer => [200, application] };
  const { user, sent } = open(<OneApplication applicationId="app" />, {
    ...routes,
    ...homes(owned),
    [`POST ${at("/tenant-applications/app/confirm")}`]: () => problem(409, "residency.owner_changed"),
  });
  await user.click(await screen.findByRole("button", { name: m.letting.confirm }));
  expect(await screen.findByText(m.errors["residency.owner_changed"]!)).toBeTruthy();
  expect(sent(`POST ${at("/tenant-applications/app/confirm")}`)).toEqual([{}]);
});

test("without the right there is nothing to press but the way back", async () => {
  open(<OneApplication applicationId="app" />, {
    [`GET ${at("/tenant-applications/app")}`]: () => [200, application],
    ...homes({ ...owned, may_as_owner: [] }),
  });
  await screen.findByText(m.letting.next.submitted);
  expect(screen.getAllByRole("button").map((button) => button.getAttribute("aria-label"))).toEqual([m.common.back]);
});

test("a number is private until its owner shares it", async () => {
  const contact = { id: "c1", kind: "phone", hint: "ending in 2345", value: "+919820012345", visibility: "private" };
  const { sent, user } = open(<Me />, {
    [`GET ${at("/my-record")}`]: () => [200, { party: { id: "p", kind: "person", display_name: "Asha Rao" }, contacts: [contact] }],
    [`PUT ${at("/my-contact-points/c1")}`]: () => [200, { ...contact, visibility: "committee" }],
  });
  const share = await screen.findByRole("switch", { name: m.me.share("+919820012345") });
  expect((share as HTMLInputElement).checked).toBe(false);
  await noFaults();
  await user.click(share);
  await waitFor(() => expect(sent(`PUT ${at("/my-contact-points/c1")}`)).toEqual([{ visibility: "committee" }]));
});

test("everybody sees who is in the committee", async () => {
  const holder = { office: "secretary", kind: "elected", display_name: "Bimal Rao", since: "2026-04-01", until: null };
  open(<Society />, {
    [`GET ${at("/committee")}`]: () => [200, { in_office_since: "2026-04-01", planned_end: null, holders: [holder] }],
  });
  expect(await screen.findByText("Bimal Rao")).toBeTruthy();
  expect(screen.getByRole("heading", { name: m.office.secretary })).toBeTruthy();
  await noFaults();
});

test("a release refuses an address without encryption", () => {
  expect(apiAddress("https://api.example/", false)).toBe("https://api.example");
  expect(apiAddress("http://192.0.2.1:8000", true)).toBe("http://192.0.2.1:8000");
  // In a browser it falls back to its own origin, never to the plain address.
  expect(apiAddress("http://api.example", false)).toBe(location.origin);
});

const due = { reference: "BL/2026-27/00011", source: "invoice", source_id: "bill-1", due_on: "2026-11-15", total: "3425.00", unpaid: "925.00" };
const bill = {
  id: "bill-1", number: "BL/2026-27/00011", kind: "regular", flat: "A-902", billed_to: "Asha Rao", starts_on: "2026-11-01",
  ends_on: "2026-11-30", bill_date: "2026-11-01", due_on: "2026-11-15", total: "3425.00", state: "part_paid", unpaid: "925.00",
};
const account = {
  id: "acc", flat: "A-902", party_name: "Asha Rao", opened_on: "2026-04-01", closed_to_bills_on: null, owed: "925.00",
  advance: "0.00", dues: [due], invoices: [bill],
};
const receipt = {
  id: "r1", number: "RC/2026-27/00004", receipt_date: "2026-11-11", account_id: "acc", flat: "A-902", member: "Asha Rao",
  amount: "2500.00", advance: "0.00", method: "cheque", status: "in_hand", payment_total: "5000.00", payer: null,
  reference: "261021", bank_name: null, cheque_date: null, paid_on: "2026-11-11", received_on: "2026-11-11",
};

test("an owner sees what is to be paid, and opens the bill", async () => {
  const { user } = open(<Dues />, {
    [`GET ${at("/my-dues")}`]: () => [200, { items: [account] }],
    [`GET ${at("/my-receipts")}`]: () => [200, { items: [receipt], next_cursor: null }],
  });
  expect(await screen.findByText("₹925")).toBeTruthy();
  expect(screen.getByText("₹925 of ₹3,425")).toBeTruthy();
  expect(await screen.findByText(`A-902, ${m.paymentStatus.in_hand}`)).toBeTruthy();
  await noFaults();
  await user.click(screen.getByRole("link", { name: "Bill for November 2026, Partly paid" }));
  await user.click(screen.getByRole("button", { name: m.dues.statement }));
  expect(went).toMatchObject([{ params: { invoiceId: "bill-1" } }, { params: { accountId: "acc" } }]);
});

test("whoever owns no flat is told why there are no bills", async () => {
  open(<Dues />, { [`GET ${at("/my-dues")}`]: () => [200, { items: [] }] });
  expect(await screen.findByText(m.dues.noneHelp)).toBeTruthy();
});

test("a bill explains itself, and a cheque's receipt says when it counts", async () => {
  open(
    <>
      <OneBill invoiceId="bill-1" />
      <OneReceipt receiptId="r1" />
    </>,
    {
      [`GET ${at("/my-invoices/bill-1")}`]: () => [200, {
        ...bill, account_id: "acc", replaces_id: null, brought_forward: "100.00", payable: "3525.00", payment_note: "Pay at the office",
        lines: [{ kind: "charge", name: "Water", amount: "425.00", inputs: { times: "1", total: "3400", weight: "1", of_all: "8" } }],
        interest: [{ reference: "BL/1", since: "2026-10-01", until: "2026-10-31", days: 31, principal: "7400.00", percent: "12.000000", amount: "75.42" }],
      }],
      [`GET ${at("/my-receipts/r1")}`]: () => [200, receipt],
    },
  ); // prettier-ignore
  expect(await screen.findByText("One of 8 equal parts of ₹3,400")).toBeTruthy();
  expect(screen.getByText("₹3,525")).toBeTruthy();
  expect(screen.getByText(m.bill.left("₹925"))).toBeTruthy();
  expect(screen.getByText("₹7,400 for 31 days at 12% a year")).toBeTruthy();
  expect(screen.getByText("Pay at the office")).toBeTruthy();
  expect(await screen.findByText(m.receipt.subject)).toBeTruthy();
  expect(screen.getByText(m.receipt.of("₹5,000"))).toBeTruthy();
  await noFaults();
});

const message = (id: string, more = {}) => ({
  id, category: "finance", title: "Bill for November 2026", body: "A-902. ₹3,425 to be paid by 15 Nov 2026.",
  source_type: "billing.invoice", source_id: "bill-1", created_at: "2026-11-01T04:30:00Z", read_at: null, ...more,
}); // prettier-ignore

test("a new bill stands on the first screen, and opening it takes it away", async () => {
  let items = [message("m2", { title: "Receipt for ₹2,500", source_type: "payments.receipt", source_id: "r1" }), message("m1")];
  const news = { [`GET ${at("/my-notifications")}`]: (): Answer => [200, { items, unread: items.length, next_cursor: null }] };
  const first = open(<Homes />, { ...homes(home), ...news });
  await first.user.click(await screen.findByRole("link", { name: /Bill for November 2026/ }));
  await first.user.click(screen.getByRole("link", { name: /Receipt for ₹2,500/ }));
  expect(went).toMatchObject([{ params: { invoiceId: "bill-1" } }, { params: { receiptId: "r1" } }]);
  await noFaults();
  first.close();

  const second = open(<OneReceipt receiptId="r1" />, {
    ...news,
    [`GET ${at("/my-receipts/r1")}`]: () => [200, receipt],
    [`POST ${at("/my-notifications/m2/read")}`]: () => {
      items = items.slice(1);
      return [204, null];
    },
  });
  await waitFor(() => expect(items).toHaveLength(1));
  second.close();

  const third = open(<Dues />, {
    ...news,
    [`GET ${at("/my-dues")}`]: () => [200, { items: [] }],
    [`POST ${at("/my-notifications/read")}`]: () => {
      items = [];
      return [204, null];
    },
  });
  await waitFor(() => expect(third.sent(`POST ${at("/my-notifications/read")}`)).toEqual([{ up_to: "m1", category: "finance" }]));
});

test("the office is told of a contract that ends soon, until they have seen it", async () => {
  let items = [
    message("c1", {
      category: "service", source_type: "assets.maintenance_contract", source_id: "lift",
      title: "A maintenance contract ends on 31 Jan 2027", body: "Lift, with Swift Lifts. Renew it, or close it if it is no longer needed.",
    }),
    message("c2", { category: "service", source_type: "complaints.complaint", title: "New complaint C-1" }),
  ]; // prettier-ignore
  const { user } = open(<ContractNews />, {
    [`GET ${at("/capabilities")}`]: () => [200, { society_status: "active", permissions: ["assets.contract.read"] }],
    [`GET ${at("/maintenance-contracts/lift")}`]: () => [200, { ends_on: "2027-01-31", covers: "Both lifts", company_name: "Swift Lifts" }],
    [`GET ${at("/my-notifications")}`]: (): Answer => [200, { items, unread: items.length, next_cursor: null }],
    [`POST ${at("/my-notifications/c1/read")}`]: () => {
      items = items.slice(1);
      return [204, null];
    },
  });
  expect(await screen.findByText(m.contractNews.ends("31 Jan 2027"))).toBeTruthy();
  expect(screen.getByText(/^Both lifts, with Swift Lifts/)).toBeTruthy();
  expect(screen.queryByText("New complaint C-1")).toBeNull();
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.contractNews.seen }));
  await waitFor(() => expect(screen.queryByText(m.contractNews.title)).toBeNull());
});

test("a receipt is saved as a PDF under its number", async () => {
  URL.createObjectURL = () => "blob:receipt";
  const saved: string[] = [];
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    saved.push(this.download);
  });
  let broken = true;
  const { user } = open(<OneReceipt receiptId="r1" />, {
    [`GET ${at("/my-receipts/r1")}`]: () => [200, receipt],
    [`GET ${at("/my-receipts/r1/pdf")}`]: () => (broken ? problem(503, "service.unavailable") : [200, "%PDF-"]),
  });
  await user.click(await screen.findByRole("button", { name: m.dues.download }));
  expect(await screen.findByText(m.errors["service.unavailable"]!)).toBeTruthy();
  broken = false;
  await user.click(screen.getByRole("button", { name: m.dues.download }));
  await waitFor(() => expect(saved).toEqual(["Receipt-RC-2026-27-00004.pdf"]));
});

test("the statement begins with the latest", async () => {
  const { user } = open(<Statement accountId="acc" />, {
    [`GET ${at("/my-dues/acc/statement")}`]: () => [200, {
      account, start: "2026-01-01", end: "2026-12-30", opening: "0.00", closing: "-75.00",
      rows: [
        { on: "2026-11-01", kind: "invoice", source_id: "bill-1", reference: "BL/1", amount: "3425.00", balance: "3425.00" },
        { on: "2026-11-11", kind: "receipt", source_id: "r1", reference: "RC/1", amount: "-3500.00", balance: "-75.00" },
      ],
    }],
  }); // prettier-ignore
  const rows = await screen.findAllByRole("link");
  expect(rows.map((row) => row.getAttribute("aria-label")?.split(",")[0])).toEqual(["Receipt", "Bill"]);
  expect(within(rows[0]!).getByText(/₹75/)).toBeTruthy();
  await noFaults();
  await user.click(rows[0]!);
  expect(went).toMatchObject([{ params: { receiptId: "r1" } }]);
});

const painting = {
  id: "n1", kind: "general", title: "Painting begins", body: "From Monday.\nPark elsewhere.", sent_at: "2027-01-10T05:00:00Z",
  show_until: "2027-02-01", current: true, unread: true,
}; // prettier-ignore
const gas = { ...painting, id: "n2", kind: "emergency", title: "Gas leak in Tower A", body: "Leave by the stairs." };
const notices = (...items: unknown[]): Record<string, Handler> => ({
  [`GET ${at("/my-notices")}`]: () => [200, { items, next_cursor: null }],
});

test("notices that still matter come first, and new ones say so", async () => {
  const old = { ...painting, id: "n3", title: "Holi", current: false, unread: false };
  const { user } = open(<Notices />, notices(gas, old, painting));
  const rows = await screen.findAllByRole("link", { name: /Gas|Holi|Painting/ });
  expect(rows.map((row) => row.getAttribute("aria-label"))).toEqual([
    m.notices.open(gas.title, true), m.notices.open(painting.title, true), "Holi",
  ]); // prettier-ignore
  await noFaults();
  await user.click(rows[1]!);
  expect(went).toMatchObject([{ params: { societyId: LAKE, noticeId: "n1" } }]);
});

test("somebody without notices is told what will be here", async () => {
  open(<Notices />);
  expect(await screen.findByText(m.notices.none)).toBeTruthy();
});

test("opening a notice tells the office once that it was read", async () => {
  let unread = true;
  const { sent } = open(<OneNotice noticeId="n1" />, {
    [`GET ${at("/my-notices/n1")}`]: () => [200, { ...painting, unread }],
    [`POST ${at("/my-notices/n1/read")}`]: () => {
      unread = false;
      return [204, null];
    },
  });
  expect(await screen.findByText(/Park elsewhere/)).toBeTruthy();
  await waitFor(() => expect(unread).toBe(false));
  await noFaults();
  expect(sent(`POST ${at("/my-notices/n1/read")}`)).toHaveLength(1);
});

test("a notice that was taken back says that it is gone", async () => {
  open(<OneNotice noticeId="n1" />, { [`GET ${at("/my-notices/n1")}`]: () => problem(404, "resource.not_found") });
  expect(await screen.findByText(m.errors["resource.not_found"]!)).toBeTruthy();
});

test("an unread emergency stands above the home", async () => {
  const { user } = open(<Homes />, { ...homes(home), ...notices(painting, gas, { ...gas, id: "n4", title: "Fire", unread: false }) });
  await user.click(await screen.findByRole("link", { name: /Gas leak/ }));
  expect(went).toMatchObject([{ params: { noticeId: "n2" } }]);
  expect(screen.queryByText("Fire")).toBeNull();
  // What is new and can wait comes below it.
  const links = screen.getAllByRole("link").map((link) => link.getAttribute("aria-label") ?? "");
  expect(links.indexOf(m.notices.open(painting.title, true))).toBeGreaterThan(links.findIndex((one) => /Gas leak/.test(one)));
});

test("somebody decides what rings on their phone", async () => {
  let push = true;
  const { sent, user } = open(<Me />, {
    [`GET ${at("/my-record")}`]: () => [200, { party: null, contacts: [] }],
    [`GET ${at("/my-alert-choices")}`]: () => [200, { items: [{ category: "service", push: true }, { category: "community", push }] }],
    [`PUT ${at("/my-alert-choices")}`]: () => {
      push = false;
      return [200, { items: [] }];
    },
  });
  const community = m.alerts.of.community!;
  await user.click(await screen.findByRole("switch", { name: community }));
  await waitFor(() => expect((screen.getByRole("switch", { name: community }) as HTMLInputElement).checked).toBe(false));
  expect(sent(`PUT ${at("/my-alert-choices")}`)).toEqual([{ category: "community", push: false }]);
});

const paper = (id: string, title: string, category: string, more = {}) => ({
  id, title, category, audience: "everyone", dated_on: "2026-11-05", note: null, unit_id: null, unit_label: null,
  file_name: `${title}.pdf`, content_type: "application/pdf", size: 240_000, number: 1, added_at: "2026-11-05T10:00:00Z",
  restricted: false, withdrawn_at: null, ...more,
}); // prettier-ignore

test("documents stand under their kind, and one opens by a link that ends soon", async () => {
  const tab = { opener: {}, location: { replace: vi.fn() }, close: vi.fn() };
  vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
  let gone = false;
  const { user } = open(<Documents />, {
    [`GET ${at("/my-documents")}`]: () => [
      200,
      {
        items: [
          paper("d1", "Water supply", "circular", { note: "From December" }),
          paper("d2", "Share certificate", "flat_paper", { unit_label: "A-902", restricted: true }),
        ],
        next_cursor: null,
      },
    ],
    [`POST ${at("/documents/d1/link")}`]: () =>
      gone ? problem(404, "resource.not_found") : [200, { url: "https://files.example/1", expires_at: "x" }],
  });
  await screen.findByText(m.documents.groups.circular);
  expect(screen.getAllByRole("heading").slice(-2).map((one) => one.textContent)).toEqual(["Papers of your flat", "Circulars"]);
  expect(screen.getByText(/A-902 · 5 Nov 2026 · PDF, 240 KB/)).toBeTruthy();
  await noFaults();
  await user.click(screen.getByRole("link", { name: m.documents.open("Water supply") }));
  await waitFor(() => expect(tab.location.replace).toHaveBeenCalledWith("https://files.example/1"));
  // Withdrawn in the meantime: the empty tab does not stay behind.
  gone = true;
  await user.click(screen.getByRole("link", { name: m.documents.open("Water supply") }));
  expect(await screen.findByText(m.errors["resource.not_found"]!)).toBeTruthy();
  expect(tab.close).toHaveBeenCalledOnce();
});

test("the society's page leads to the documents", async () => {
  const { user } = open(<Society />, {
    [`GET ${at("/committee")}`]: () => [200, { holders: [], in_office_since: null, planned_end: null }],
  });
  await user.click(await screen.findByRole("link", { name: m.documents.title }));
  expect(went).toMatchObject([{ pathname: "/s/[societyId]/documents" }]);
});

// Complaints

const problemRow = {
  id: "c1", reference: "C-2027-0007", title: "The tap drips", category: "plumbing", priority: "normal", place: "home",
  location: "Kitchen", unit_id: "u1", unit_label: "A-902", node_id: null, building: null, status: "resolved",
  outcome: null, assignee: "Ganesh", helper: null, due_at: "2027-01-12T04:30:00Z", late: false, escalated_at: null,
  raised_at: "2027-01-10T04:30:00Z", unread: true,
}; // prettier-ignore
const told = {
  id: "e1", kind: "raised", at: "2027-01-10T04:30:00Z", by: "Asha Rao", by_me: true, note: null, internal: false,
  assignee: null, helper: null, until: null, rating: null, photos: [{ id: "p1" }],
}; // prettier-ignore
const complaint = {
  ...problemRow, version: 3, details: "A glass in an hour", raised_by: "Asha Rao", by_office: false, assignee_id: "g",
  shared_with_owner: false, resolved_at: "2027-01-11T04:30:00Z", closed_at: null, rating: null,
  timeline: [told, { ...told, id: "e2", kind: "resolved", by: "Ganesh", by_me: false, note: "New washer", photos: [] }],
  may: ["comment", "confirm", "reopen"],
}; // prettier-ignore
const oneComplaint = (row: () => object): Record<string, Handler> => ({
  [`GET ${at("/complaints/c1")}`]: () => [200, row()],
  [`POST ${at("/complaints/c1/photo-links")}`]: () => [200, { items: [{ id: "p1", url: "https://files.example/p1" }] }],
});
const complains = { ...home, may_at_home: [...home.may_at_home, "complaints.home.create"] };

test("the first screen shows open complaints, and offers a new one to whoever may make it", async () => {
  const { user } = open(<Homes />, {
    ...homes(complains),
    [`GET ${at("/my-complaints")}`]: () => [
      200,
      { items: [problemRow, { ...problemRow, id: "c2", title: "Old", status: "closed", outcome: "done" }], next_cursor: null },
    ],
  });
  await user.click(await screen.findByRole("link", { name: m.complaints.open("The tap drips", true) }));
  expect(screen.queryByText("Old")).toBeNull();
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.complaints.add }));
  expect(went).toMatchObject([
    { pathname: "/s/[societyId]/complaints/[complaintId]", params: { complaintId: "c1" } },
    { pathname: "/s/[societyId]/complaints/new" },
  ]);
});

test("a new complaint needs its kind, and names the photos that were sent", async () => {
  vi.stubGlobal("fetch", async () => new Response(null));
  photosToPick.push({ uri: "blob:1", file: new File(["x"], "tap.png", { type: "image/png" }) });
  const { sent, user } = open(<NewComplaint />, {
    ...homes(complains, home),
    [`POST ${at("/files")}`]: () => [201, { file_id: "f1", url: "https://files.example/up", method: "PUT", headers: {}, expires_at: "x" }],
    [`POST ${at("/files/f1/check")}`]: () => [200, {}],
    [`POST ${at("/my-complaints")}`]: () => [201, complaint],
  });
  await user.type(await screen.findByLabelText(m.complaints.what), "The tap drips");
  await user.click(screen.getByRole("button", { name: m.complaints.send }));
  expect(screen.getByText(m.fields.uuid_type!)).toBeTruthy();
  await user.click(screen.getByRole("radio", { name: m.complaintCategory.plumbing }));
  await user.click(screen.getByRole("button", { name: m.complaints.choose }));
  expect(await screen.findByRole("button", { name: m.complaints.removePhoto(1) })).toBeTruthy();
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.complaints.send }));
  await waitFor(() => expect(went).toHaveLength(1));
  expect(sent(`POST ${at("/my-complaints")}`)).toEqual([
    {
      unit_id: "u1", title: "The tap drips", details: null, category: "plumbing", priority: "normal", place: "home",
      location: null, photos: ["f1"],
    },
  ]); // prettier-ignore
  vi.unstubAllGlobals();
});

test("a resident says that it is put right, and how well", async () => {
  let row: object = complaint;
  const { sent, user } = open(<OneComplaint complaintId="c1" />, {
    ...oneComplaint(() => row),
    [`POST ${at("/complaints/c1/confirm")}`]: () => {
      row = { ...complaint, status: "closed", outcome: "done", rating: 4, may: ["reopen"] };
      return [200, row];
    },
  });
  expect(await screen.findByText(m.complaints.asked, { selector: "h2" })).toBeTruthy();
  expect(await screen.findByRole("link", { name: m.complaints.photo(1) })).toBeTruthy();
  expect(screen.queryByRole("button", { name: m.complaints.resolve })).toBeNull();
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.complaints.yes }));
  const sheet = await openSheet();
  expect(sheet.queryByRole("button", { name: m.complaints.send })).toBeNull();
  await user.click(sheet.getByRole("radio", { name: m.complaints.ratings["4"] }));
  await noFaults();
  await user.click(sheet.getByRole("button", { name: m.complaints.send }));
  await waitFor(() => expect(screen.queryByText(m.complaints.asked, { selector: "h2" })).toBeNull());
  expect(sent(`POST ${at("/complaints/c1/confirm")}`)).toEqual([{ rating: 4, note: null }]);
});

test("whoever works on it sees it first, and ends it with some words", async () => {
  const row = { ...complaint, status: "in_progress", late: true, may: ["comment", "note", "start", "hold", "resolve"] };
  const first = open(<Complaints />, {
    ...homes(),
    [`GET ${at("/my-complaint-work")}`]: () => [200, { items: [{ ...problemRow, status: "in_progress" }], next_cursor: null }],
  });
  expect(await screen.findByText(m.complaints.forYou)).toBeTruthy();
  expect(screen.queryByRole("button", { name: m.complaints.add })).toBeNull();
  await noFaults();
  first.close();
  const { sent, user } = open(<OneComplaint complaintId="c1" />, {
    ...oneComplaint(() => row),
    [`POST ${at("/complaints/c1/resolve")}`]: () => [200, row],
    [`POST ${at("/complaints/c1/notes")}`]: () => [201, row],
  });
  await user.click(await screen.findByRole("button", { name: m.complaints.resolve }));
  const sheet = await openSheet();
  await user.type(sheet.getByLabelText(m.complaints.done), "New washer");
  await user.click(sheet.getByRole("button", { name: m.complaints.resolve }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(sent(`POST ${at("/complaints/c1/resolve")}`)).toEqual([{ note: "New washer", photos: [] }]);
  await user.type(screen.getByLabelText(m.complaints.write), "Third time");
  await user.click(screen.getByRole("switch", { name: m.complaints.onlyOffice }));
  await user.click(screen.getByRole("button", { name: m.complaints.send }));
  await waitFor(() => expect(sent(`POST ${at("/complaints/c1/notes")}`)).toEqual([{ text: "Third time", photos: [] }]));
});

test("staff without a flat see their work, and not that no flat is recorded", async () => {
  open(<Homes />, {
    ...homes(),
    [`GET ${at("/capabilities")}`]: () => [200, { society_status: "active", permissions: ["complaints.complaint.work"] }],
  });
  expect(await screen.findByText(m.complaints.nothingToDo)).toBeTruthy();
  expect(screen.queryByText(m.home.none)).toBeNull();
  await noFaults();
});
