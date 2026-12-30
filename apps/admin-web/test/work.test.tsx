import { screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { m } from "../src/i18n";
import { at, GREEN, noFaults, open, problem } from "./harness";

const READ = ["society.structure.read", "people.party.read", "property.register.read"];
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
