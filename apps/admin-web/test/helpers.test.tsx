import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { m } from "../src/i18n";
import { at, GREEN, noFaults, open, problem } from "./harness";

const OFFICE = ["society.structure.read", "visitors.helper.manage", "visitors.entry.read", "property.register.read"];
const helper = {
  id: "h1", version: 1, number: "48213", name: "Sunita", kind: "maid", flats: [] as unknown[], inside_since: null,
  added_by: "Asha", added_at: "2027-01-10T05:00:00Z", ended_at: null, ended_reason: null,
}; // prettier-ignore
const flat = { id: "l1", unit_label: "A-101", building: "Tower A", status: "proposed" };
const LIST = `GET ${at("/helpers")}`;

test("the office adds somebody and a flat, which is asked first", async () => {
  let saved = { ...helper };
  let refusals = 1;
  const { calls, user } = open(
    `/s/${GREEN}/helpers`,
    {
      [LIST]: () => [200, { items: [saved], next_cursor: null }],
      [`POST ${at("/helpers")}`]: () => [201, helper],
      [`GET ${at("/units/unit-A-101/register")}`]: () => [200, {
        occupancies: [
          { id: "o1", since: "2026-01-01", until: null, primary: { display_name: "Eva" } },
          { id: "o2", since: "2026-01-01", until: null, primary: { display_name: "Devan" } },
          { id: "o0", since: "2020-01-01", until: "2025-01-01", primary: { display_name: "Gone" } },
        ],
      }],
      [`POST ${at("/helpers/h1/flats")}`]: () => {
        if (refusals-- > 0)
          return problem(422, "request.invalid", [{ field: "body.occupancy_id", code: "choose_household", message: "" }]);
        saved = { ...helper, flats: [flat] };
        return [201, saved];
      },
      [`POST ${at("/helper-flats/l1/remove")}`]: () => [200, helper],
    },
    OFFICE,
  ); // prettier-ignore
  await user.click(await screen.findByRole("button", { name: m.helperPage.add }));
  await user.type(screen.getByLabelText(m.helperPage.name), "Sunita");
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.common.add }));
  await user.click(await screen.findByRole("button", { name: m.helperPage.addFlat }));
  await user.type(await screen.findByRole("searchbox", { name: m.unitPicker.flat }), "A-1");
  await user.click(await screen.findByRole("button", { name: "A-101" }));
  await user.click(screen.getByRole("button", { name: m.common.add }));
  await screen.findByRole("option", { name: "Devan" });
  expect(screen.queryByRole("option", { name: "Gone" })).toBeNull();
  await user.selectOptions(screen.getByLabelText(m.helperPage.household), "Devan");
  await user.click(screen.getByRole("button", { name: m.common.add }));
  const dialog = within(await screen.findByRole("dialog", { name: "Sunita" }));
  expect(dialog.getByText(m.helperStatus.proposed)).toBeTruthy();
  await noFaults();
  await user.click(dialog.getByRole("button", { name: m.helperPage.removeFlat("A-101") }));
  expect(await dialog.findByText(m.helperPage.noFlats)).toBeTruthy();
  const bodies = (route: string) => calls.filter((call) => call.route === route).map((call) => call.body);
  expect(bodies(`POST ${at("/helpers")}`)).toEqual([{ name: "Sunita", kind: "maid" }]);
  expect(bodies(`POST ${at("/helpers/h1/flats")}`)).toEqual([
    { unit_id: "unit-A-101", occupancy_id: null },
    { unit_id: "unit-A-101", occupancy_id: "o2" },
  ]);
});

test("a name is corrected, attendance looked up, and somebody is taken off with a reason", async () => {
  const stays = [
    { id: "s2", entered_at: "2027-01-15T02:45:00Z", left_at: null, exit_missed: false, gate: "Main gate" },
    { id: "s1", entered_at: "2027-01-14T02:45:00Z", left_at: null, exit_missed: true, gate: null },
  ];
  const { calls, user } = open(
    `/s/${GREEN}/helpers`,
    {
      [LIST]: () => [200, { items: [{ ...helper, flats: [{ ...flat, status: "active" }] }], next_cursor: null }],
      [`PUT ${at("/helpers/h1")}`]: () => [200, { ...helper, version: 2, name: "Sunita Kamble" }],
      [`GET ${at("/helpers/h1/stays")}`]: () => [200, { items: stays, next_cursor: null }],
      [`POST ${at("/helpers/h1/end")}`]: () => [200, helper],
    },
    OFFICE,
  );
  await user.click(await screen.findByRole("button", { name: m.helperPage.open("Sunita") }));
  await user.click(screen.getByRole("button", { name: m.helperPage.change }));
  await user.type(screen.getByLabelText(m.helperPage.name), " Kamble");
  await user.click(screen.getByRole("button", { name: m.common.save }));
  await screen.findByRole("dialog", { name: "Sunita Kamble" });
  await user.click(screen.getByRole("button", { name: m.helperPage.attendance }));
  expect(await screen.findByText(m.helperPage.missed)).toBeTruthy();
  expect(screen.getByText(m.helperPage.still)).toBeTruthy();
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.common.close }));
  await user.click(screen.getByRole("button", { name: m.helperPage.end }));
  await user.type(screen.getByLabelText(m.common.reason), "Decided by the committee");
  await user.click(screen.getByRole("button", { name: m.helperPage.end }));
  await screen.findByRole("button", { name: m.helperPage.open("Sunita") });
  const last = calls.filter((call) => /^(PUT|POST) \/soc/.test(call.route)).map((call) => call.body);
  expect(last).toEqual([{ version: 1, name: "Sunita Kamble", kind: "maid" }, { reason: "Decided by the committee" }]);
});

test("whoever may not keep the list has no way to it", async () => {
  open(`/s/${GREEN}/gate`, { [`GET ${at("/incidents")}`]: () => [200, { items: [], next_cursor: null }] }, ["visitors.incident.read"]);
  await screen.findByText(m.gatePage.noIncidents);
  expect(screen.queryByRole("link", { name: m.gateNav.helpers })).toBeNull();
});
