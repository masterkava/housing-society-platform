import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { m } from "../src/i18n";
import { at, GREEN, noFaults, open, problem } from "./harness";

const SECRETARY = [
  "society.structure.read", "visitors.entry.read", "visitors.gate.manage", "visitors.incident.read",
  "visitors.incident.close",
];
const visit = {
  id: "v1", kind: "guest", status: "inside", visitor_name: "Ravi", company: null, people_count: 2,
  vehicle_number: "MH12AB1234", unit_label: "A-101", gate: "Main gate", arrived_at: "2027-01-15T10:00:00Z",
  answer_by: "2027-01-15T10:03:00Z", basis: "called", reason: "Spoke to the flat", answered_by: null,
  entered_at: "2027-01-15T10:04:00Z", ended_at: null, recorded_by: "Guru",
};
const settings = {
  version: null, no_answer: "call", answer_minutes: 3,
  gates: [{ id: "g1", version: 1, name: "Main gate", in_use: true }],
};
const incident = {
  id: "i1", kind: "stranger", description: "A person tried several doors", gate: "Main gate", reported_by: "Guru",
  reported_at: "2027-01-15T10:00:00Z", outcome: null, closed_at: null,
};

test("the office sees who came and on whose word, and narrows the list to one flat", async () => {
  const { calls, user } = open(
    `/s/${GREEN}/visitors?show=without_answer`,
    { [`GET ${at("/visits")}`]: () => [200, { items: [visit], next_cursor: null }] },
    SECRETARY,
  );
  const row = (await screen.findByRole("rowheader", { name: /Ravi/ })).closest("tr")!;
  expect(within(row).getByText("Spoke to the flat")).toBeTruthy();
  expect(within(row).getByText(m.entryBasis.called)).toBeTruthy();
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.visitorLog.pick }));
  await user.type(await screen.findByRole("searchbox"), "A-1");
  await user.click(await screen.findByRole("button", { name: "A-101" }));
  expect(await screen.findByRole("button", { name: m.visitorLog.anyFlat })).toBeTruthy();
  const asked = calls.filter((call) => call.route === `GET ${at("/visits")}`).map((call) => new URL(call.request.url).searchParams);
  expect(asked[0]!.get("show")).toBe("without_answer");
  expect(asked.at(-1)!.get("unit_id")).toBe("unit-A-101");
});

test("the rule and the gates are changed, and a taken name is explained", async () => {
  const { calls, user } = open(
    `/s/${GREEN}/gate`,
    {
      [`GET ${at("/incidents")}`]: () => [200, { items: [], next_cursor: null }],
      [`GET ${at("/gate-settings")}`]: () => [200, settings],
      [`PUT ${at("/gate-settings")}`]: () => [204, null],
      [`POST ${at("/gates")}`]: () =>
        problem(422, "request.invalid", [{ field: "body.name", code: "name_taken", message: "" }]),
    },
    SECRETARY,
  );
  await user.click(await screen.findByRole("button", { name: `${m.common.change}: ${m.gatePage.rule}` }));
  await user.selectOptions(screen.getByLabelText(m.gatePage.what), "supervisor");
  await user.click(screen.getByRole("button", { name: m.common.save }));
  await user.click(await screen.findByRole("button", { name: m.gatePage.add }));
  await user.type(screen.getByLabelText(m.gatePage.name), "Main gate");
  await user.click(screen.getByRole("button", { name: m.common.add }));
  expect(await screen.findByText(m.fields.name_taken!)).toBeTruthy();
  await noFaults();
  expect(calls.find((call) => call.route.startsWith("PUT"))?.body).toEqual({
    version: null, no_answer: "supervisor", answer_minutes: 3,
  });
});

test("an incident is closed with what was done, and whoever may only read sees no button", async () => {
  const routes = {
    [`GET ${at("/incidents")}`]: () => [200, { items: [incident], next_cursor: null }] as [number, unknown],
    [`POST ${at("/incidents/i1/close")}`]: () => [200, { ...incident, outcome: "Police told", closed_at: "2027-01-15T11:00:00Z" }] as [number, unknown],
  };
  const { calls, user } = open(`/s/${GREEN}/gate`, routes, ["visitors.incident.read", "visitors.incident.close"]);
  await user.click(await screen.findByRole("button", { name: m.gatePage.closeOne(m.incidentKind.stranger) }));
  await user.type(screen.getByLabelText(m.gatePage.outcome), "Police told");
  await user.click(screen.getByRole("button", { name: m.gatePage.close }));
  await screen.findByText(incident.description);
  expect(calls.find((call) => call.route.startsWith("POST /soc"))?.body).toEqual({ outcome: "Police told" });
});

test("a committee member reads incidents without a way to close them or to see visitors", async () => {
  open(
    `/s/${GREEN}/gate`,
    { [`GET ${at("/incidents")}`]: () => [200, { items: [incident], next_cursor: null }] },
    ["visitors.incident.read"],
  );
  await screen.findByText(incident.description);
  expect(screen.queryByRole("button", { name: m.gatePage.closeOne(m.incidentKind.stranger) })).toBeNull();
  expect(screen.queryByRole("link", { name: m.gateNav.visitors })).toBeNull();
});
