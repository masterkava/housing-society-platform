import { screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { m } from "../src/i18n";
import { at, GREEN, noFaults, open, problem, profile, TOWER, unit } from "./harness";

const OFFICE = [
  "society.profile.read",
  "society.structure.read",
  "people.party.read",
  "people.party.update",
  "people.contact.read",
  "access.invitation.create",
  "property.register.read",
  "property.register.update",
  "property.occupancy.manage",
  "property.household.manage",
  "property.member.read",
  "property.member.manage",
];
const person = (id: string, display_name: string) => ({ id, kind: "person", display_name });
const [asha, bimal, neel] = [person("asha", "Asha Rao"), person("bimal", "Bimal Rao"), person("neel", "Neel Shah")];
const owner = (who: typeof asha) => ({ ...who, numerator: 1, denominator: 2 });
const held = { since: "2019-03-12", until: null };
const tenure = { id: "tenure", ...held, basis: "resale", document: null, primary_party_id: "asha", owners: [owner(asha), owner(bimal)] };
const letting = {
  id: "home",
  kind: "let",
  household: 1,
  ...held,
  end_reason: null,
  primary: neel,
  children_count: 2,
  lease: { starts: "2026-01-01", ends: "2026-11-30", document: null, police_check: "submitted", version: 1 },
  occupants: [
    { ...neel, occupant_id: "o1", relationship: "primary", ...held },
    { ...person("ira", "Ira Shah"), occupant_id: "o2", relationship: "spouse", ...held },
  ],
  vehicles: [{ id: "car", kind: "car", registration_number: "MH12AB1234", ...held }],
  delegations: [],
};
const register = (parts: object = {}) => ({
  unit_id: "unit-A-101",
  unit_label: "A-101",
  ownership: [tenure],
  occupancies: [letting],
  members: [
    { id: "member", party: asha, member_class: "member", register_number: "7", holder_order: 1, ...held },
  ],
  certificates: [],
  parking: [],
  ...parts,
});
const flat = {
  [`GET ${at("/units/unit-A-101")}`]: () =>
    [200, { ...unit("A-101", "1"), construction_cost: null, measurements: [] }] as [number, unknown],
  [`GET ${at("/units/unit-A-101/register")}`]: () => [200, register()] as [number, unknown],
  [`GET ${at("/profile")}`]: () => [200, profile] as [number, unknown],
  [`GET ${at("/party-flats")}`]: () =>
    [200, { items: [{ party_id: "neel", unit_id: "u", label: "B-9", owns: true, lives_there: false }] }] as [
      number,
      unknown,
    ],
  [`GET ${at("/parties")}`]: () => [200, { items: [neel], next_cursor: null }] as [number, unknown],
};
const PAGE = `/s/${GREEN}/flats/unit-A-101`;

test("a flat shows its owners, who lives there and its members", async () => {
  open(PAGE, flat, OFFICE);
  const owners = within((await screen.findByRole("heading", { name: m.register.owners })).closest("section")!);
  expect(owners.getAllByText("1/2")).toHaveLength(2);
  const living = within(screen.getByRole("heading", { name: m.register.living }).closest("section")!);
  for (const text of ["Neel Shah", "Ira Shah", m.register.children(2), "MH12AB1234"])
    expect(living.getByText(text)).toBeTruthy();
  expect(screen.getByText(new RegExp(m.members.number("7")))).toBeTruthy();
  await noFaults();
});

test("a sale is sent with exact shares, and wrong shares are explained", async () => {
  const { calls, user } = open(
    PAGE,
    {
      ...flat,
      [`POST ${at("/units/unit-A-101/ownership")}`]: () =>
        problem(422, "request.invalid", [{ field: "body.owners", code: "shares_total", message: "x" }]),
    },
    OFFICE,
  );
  await user.click(await screen.findByRole("button", { name: m.register.transfer }));
  const dialog = within(screen.getByRole("dialog"));
  await user.type(dialog.getByLabelText(m.register.firstOwner), "neel");
  // Two people of one name are told apart by their flats.
  await user.click(await dialog.findByRole("button", { name: "Neel Shah B-9" }));
  await user.type(dialog.getByLabelText(m.register.share), "1/3");
  await noFaults();
  await user.click(dialog.getByRole("button", { name: m.common.save }));
  expect(await dialog.findByText(m.fields.shares_total!)).toBeTruthy();
  const sent = calls.find((call) => call.route.startsWith("POST /societies"))!;
  expect(sent.body).toMatchObject({
    owners: [{ party_id: "neel", numerator: 1, denominator: 3 }],
    primary_party_id: "neel",
    basis: "resale",
    document: null,
  });
});

test("somebody new is added while filling in a form", async () => {
  const { calls, user } = open(
    PAGE,
    {
      ...flat,
      [`GET ${at("/units/unit-A-101/register")}`]: () => [200, register({ occupancies: [] })],
      [`GET ${at("/parties")}`]: () => [200, { items: [], next_cursor: null }],
      [`POST ${at("/parties")}`]: () => [201, { ...person("tara", "Tara Iyer"), contacts: [], documents: [] }],
      [`POST ${at("/units/unit-A-101/occupancies")}`]: () => [201, letting],
    },
    OFFICE,
  );
  await user.click(await screen.findByRole("button", { name: m.register.moveIn }));
  const dialog = within(screen.getByRole("dialog"));
  await user.click(dialog.getByLabelText(m.occupancy.let));
  await user.type(dialog.getByLabelText(m.register.head), "Tara Iyer");
  await user.click(await dialog.findByRole("button", { name: m.people.addNew("Tara Iyer") }));
  await user.type(dialog.getByLabelText(m.people.phone), "9000000001");
  await user.click(dialog.getAllByRole("button", { name: m.people.addNew("Tara Iyer") }).at(-1)!);
  await dialog.findByText("Tara Iyer");
  await user.click(dialog.getByRole("button", { name: m.register.moveIn }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  const sent = calls.filter((call) => call.route.startsWith("POST /societies")).map((call) => call.body);
  expect(sent).toMatchObject([
    { display_name: "Tara Iyer", contacts: [{ kind: "phone", value: "9000000001" }] },
    // Without an end there is no agreement yet.
    { kind: "let", primary_party_id: "tara", children_count: 0, lease: null },
  ]);
});

test("whoever may only read the register gets no buttons", async () => {
  open(PAGE, flat, ["society.structure.read", "property.register.read"]);
  await screen.findByRole("heading", { name: m.register.owners });
  expect(within(screen.getByRole("main")).queryAllByRole("button")).toEqual([]);
  expect(screen.queryByRole("heading", { name: m.members.title })).toBeNull();
});

test("the windows of the building say who lives there", async () => {
  const line = (label: string, lived_in_by: string | null) => ({
    unit_id: `unit-${label}`,
    label,
    node_id: TOWER,
    floor_label: "1",
    owners: [],
    lived_in_by,
    residents: [],
  });
  open(
    `/s/${GREEN}/buildings`,
    { [`GET ${at("/register")}`]: () => [200, { items: [line("A-101", "let"), line("A-201", null)], next_cursor: null }] },
    OFFICE,
  );
  const legend = await screen.findByRole("list", { name: m.lived.label });
  expect(within(legend).getAllByRole("listitem").map((item) => item.textContent)).toEqual([
    `${m.lived.let} 1`,
    `${m.lived.empty} 1`,
  ]);
  expect(screen.getByRole("link", { name: "A-101" }).title).toBe(m.lived.let);
  await noFaults();
});

test("a private number is shown only after asking for it", async () => {
  const contact = { id: "c1", kind: "phone", hint: "ending in 0001", value: null, visibility: "private" };
  const party = { ...neel, version: 1, merged_into: null, signs_in: false, contacts: [contact], documents: [] };
  const { calls, user } = open(
    `/s/${GREEN}/people/neel`,
    {
      ...flat,
      [`GET ${at("/parties/neel")}`]: () => [200, party],
      [`POST ${at("/contact-points/c1/reveal")}`]: () => [200, { value: "+919000000001" }],
      [`POST ${at("/contact-points/c1/invite")}`]: () => [204, null],
    },
    OFFICE,
  );
  expect(await screen.findByText("ending in 0001")).toBeTruthy();
  expect(calls.some((call) => call.route.includes("reveal"))).toBe(false);
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.people.show }));
  expect(await screen.findByText("+919000000001")).toBeTruthy();
  await user.click(screen.getByRole("button", { name: m.people.invite }));
  expect(await screen.findByText(new RegExp(m.people.invited))).toBeTruthy();
});
