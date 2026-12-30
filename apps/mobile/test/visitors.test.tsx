import { screen, waitFor } from "@testing-library/react";
import { expect, test } from "vitest";

import { GateExpected, GateInside, GateMore, GateNow, GatePlace } from "../src/features/gate";
import { Homes } from "../src/features/home";
import { passTime, spanOf, Visitors } from "../src/features/visitors";
import { m } from "../src/i18n";
import { at, LAKE, noFaults, open, openSheet, problem, type Answer } from "./harness";
import { went } from "./setup";

const NOON = "2027-01-15T06:30:00Z";
const visit = {
  id: "v1", kind: "delivery", status: "waiting", visitor_name: null, company: "Zomato", people_count: 1,
  vehicle_number: null, unit_label: "A-902", gate: "Main gate", arrived_at: NOON, answer_by: NOON, basis: null,
  reason: null, answered_by: null, entered_at: null, ended_at: null,
};
const mine = {
  homes: [{ occupancy_id: "occ", unit_label: "A-902", deliveries: "ask" }],
  open: [visit],
  passes: [
    {
      id: "p1", kind: "guest", visitor_name: "Meera", people_count: 3, admitted: 1, vehicle_number: null,
      unit_label: "A-902", valid_from: NOON, valid_until: "2027-01-15T12:30:00Z", code: "048213",
    },
  ],
};
const nobody = { homes: [], open: [], passes: [] };
const past = { [`GET ${at("/my-visits")}`]: (): Answer => [200, { items: [], next_cursor: null }] };

test("a resident answers the gate, and only a delivery can stay there", async () => {
  let now: typeof mine = { ...mine, open: [visit, { ...visit, id: "v2", kind: "guest", company: "", visitor_name: "Ravi" } as never] };
  const { sent, user } = open(<Visitors />, {
    ...past,
    [`GET ${at("/my-visitors")}`]: () => [200, now],
    [`POST ${at("/visits/v1/answer")}`]: () => {
      now = { ...mine, open: [{ ...visit, status: "keep_parcel" }] };
      return [200, now.open[0]];
    },
  });
  await screen.findByText(m.visitors.atGate("Zomato"));
  await noFaults();
  expect(screen.queryByRole("button", { name: `${m.visitors.leave}: Ravi` })).toBeNull();
  await user.click(screen.getByRole("button", { name: `${m.visitors.leave}: Zomato` }));
  expect(await screen.findByText(m.visitStatus.keep_parcel)).toBeTruthy();
  expect(sent(`POST ${at("/visits/v1/answer")}`)).toEqual([{ answer: "leave_at_gate" }]);
});

test("an answer that comes too late is explained", async () => {
  const { user } = open(<Visitors />, {
    ...past,
    [`GET ${at("/my-visitors")}`]: () => [200, mine],
    [`POST ${at("/visits/v1/answer")}`]: () => problem(409, "visitors.not_now"),
  });
  await user.click(await screen.findByRole("button", { name: `${m.visitors.letIn}: Zomato` }));
  expect(await screen.findByText(m.errors["visitors.not_now"]!)).toBeTruthy();
});

test("a resident expects somebody and gets a code to pass on", async () => {
  const { sent, user } = open(<Visitors />, {
    ...past,
    [`GET ${at("/my-visitors")}`]: () => [200, { ...mine, open: [], passes: [] }],
    [`POST ${at("/occupancies/occ/visitor-passes")}`]: () => [201, mine.passes[0]],
  });
  await user.click(await screen.findByRole("button", { name: m.visitors.expect }));
  const form = await openSheet();
  await noFaults();
  await user.type(form.getByLabelText(m.visitors.name), "Meera");
  await user.click(form.getByRole("button", { name: m.visitors.more }));
  await user.click(form.getByRole("radio", { name: m.visitors.otherDay }));
  await user.click(form.getByRole("button", { name: m.common.save }));
  expect(form.getByText(m.fields.date_needed!)).toBeTruthy();
  await user.type(form.getByLabelText(m.visitors.date), "15012027");
  await user.click(form.getByRole("radio", { name: m.visitors.times.evening }));
  await user.click(form.getByRole("button", { name: m.common.save }));
  expect(await screen.findByText("048213")).toBeTruthy();
  expect(sent(`POST ${at("/occupancies/occ/visitor-passes")}`)).toEqual([
    {
      kind: "guest", visitor_name: "Meera", people_count: 2, vehicle_number: null,
      valid_from: "2027-01-15T11:30:00.000Z", valid_until: "2027-01-15T17:30:00.000Z",
    },
  ]);
});

test("a whole day is the day in India", () => {
  expect(spanOf("2027-01-15", "any")).toEqual({
    valid_from: "2027-01-14T18:30:00.000Z", valid_until: "2027-01-15T18:30:00.000Z",
  });
  expect(passTime(spanOf("2027-01-15", "any"))).toBe("15 Jan 2027, any time");
  expect(passTime(spanOf("2027-01-15", "evening"))).toBe("15 Jan 2027, 5:00 pm to 11:00 pm");
  expect(passTime({ valid_from: NOON, valid_until: "2027-01-16T06:00:00Z" })).toBe(
    "15 Jan 2027, 12:00 pm to 16 Jan 2027, 11:30 am",
  );
});

test("a pass is cancelled, and deliveries are decided once for all", async () => {
  const { sent, user } = open(<Visitors />, {
    ...past,
    [`GET ${at("/my-visitors")}`]: () => [200, { ...mine, open: [] }],
    [`POST ${at("/visitor-passes/p1/cancel")}`]: () => [204, null],
    [`PUT ${at("/occupancies/occ/delivery-choice")}`]: () => [204, null],
  });
  await user.click(await screen.findByRole("radio", { name: m.deliveries.leave_at_gate }));
  await waitFor(() => expect(sent(`PUT ${at("/occupancies/occ/delivery-choice")}`)).toEqual([{ choice: "leave_at_gate" }]));
  await user.click(screen.getByRole("button", { name: m.visitors.cancelOne("Meera") }));
  const sheet = await openSheet();
  await user.click(sheet.getByRole("button", { name: m.visitors.cancelOne("Meera") }));
  await waitFor(() => expect(sent(`POST ${at("/visitor-passes/p1/cancel")}`)).toHaveLength(1));
});

test("an owner who lives elsewhere is told why there is nothing", async () => {
  open(<Visitors />, { [`GET ${at("/my-visitors")}`]: () => [200, nobody] });
  expect(await screen.findByText(m.visitors.none)).toBeTruthy();
  expect(screen.queryByRole("button", { name: m.visitors.expect })).toBeNull();
});

test("a guard without a flat goes straight to the gate", async () => {
  open(<Homes />, {
    [`GET ${at("/homes")}`]: () => [200, { items: [] }],
    [`GET ${at("/capabilities")}`]: () => [200, { society_status: "active", permissions: ["visitors.entry.record"] }],
  });
  await waitFor(() => expect(went).toContainEqual({ pathname: "/s/[societyId]/gate/now", params: { societyId: LAKE } }));
});

// The gate

const { gate: _gate, reason: _reason, answered_by: _by, ...shown } = visit;
const guest = {
  ...shown, id: "g1", kind: "guest", visitor_name: "Ravi", company: null, building: "Tower A", host: "Asha Rao",
  status: "unanswered", without_answer: "called",
};
const expected = {
  id: "p1", kind: "guest", visitor_name: "Meera", people_left: 3, vehicle_number: null, unit_label: "A-902",
  building: "Tower A", host: "Asha Rao", valid_from: NOON, valid_until: "2027-01-15T18:00:00Z",
};
const board = { now: "2027-01-15T07:00:00Z", gates: [{ id: "main", name: "Main gate" }], visits: [guest], expected: [expected] };
const GATE = `GET ${at("/gate")}`;

test("a guard finds the flat and asks it", async () => {
  const flat = {
    unit_id: "u1", label: "A-902", building: "Tower A",
    households: [{ occupancy_id: "one", host: "Asha Rao" }, { occupancy_id: "two", host: "Eva Roy" }],
  };
  let refusals = 1;
  const { sent, calls, user } = open(<GatePlace><GateNow /></GatePlace>, {
    [GATE]: () => [200, { ...board, visits: [] }],
    [`GET ${at("/gate/flats")}`]: () => [200, { items: [flat] }],
    [`POST ${at("/gate/visits")}`]: () => (refusals-- > 0 ? problem(503, "service.unavailable") : [201, guest]),
  });
  await user.click(await screen.findByRole("button", { name: m.gate.add }));
  const form = await openSheet();
  await user.click(form.getByRole("button", { name: m.gate.ask }));
  expect(form.getByText(m.fields.missing!)).toBeTruthy();
  await user.type(form.getByLabelText(m.gate.flat), "902");
  await user.click(await form.findByRole("link", { name: "A-902, Asha Rao, Eva Roy" }));
  await user.click(form.getByRole("radio", { name: "Eva Roy" }));
  await user.type(form.getByLabelText(m.gate.name), "Ravi");
  await noFaults();
  await user.click(form.getByRole("button", { name: m.gate.ask }));
  await form.findByText(m.errors["service.unavailable"]!);
  await user.click(form.getByRole("button", { name: m.gate.ask }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  const route = `POST ${at("/gate/visits")}`;
  expect(sent(route)[1]).toEqual({
    kind: "guest", gate_id: "main", unit_id: "u1", occupancy_id: "two", visitor_name: "Ravi", company: null,
    people_count: 1, vehicle_number: null,
  });
  // The second try is the same visitor for the server.
  const keys = calls.filter((call) => call.route === route).map((call) => call.key);
  expect(keys[0]).toMatch(/^[A-Za-z0-9_-]{8,100}$/);
  expect(keys[1]).toBe(keys[0]);
});

test("without an answer the guard has to say who said yes", async () => {
  const { sent, user } = open(<GateNow />, {
    [GATE]: () => [200, board],
    [`POST ${at("/gate/visits/g1/move")}`]: () => [200, { ...guest, status: "inside" }],
  });
  await user.click(await screen.findByRole("button", { name: m.gate.called }));
  const sheet = await openSheet();
  await noFaults();
  await user.type(sheet.getByLabelText(m.gate.who), "Asha on the intercom");
  await user.click(sheet.getByRole("button", { name: m.gate.letInOne("Ravi") }));
  await waitFor(() =>
    expect(sent(`POST ${at("/gate/visits/g1/move")}`)).toEqual([{ to: "inside", reason: "Asha on the intercom" }]),
  );
});

test("a refused visitor cannot be let in, and an approved one with one tap", async () => {
  const { sent, user } = open(<GateNow />, {
    [GATE]: () => [
      200,
      {
        ...board,
        visits: [
          { ...guest, id: "no", status: "refused", without_answer: null },
          { ...guest, id: "yes", visitor_name: "Sam", status: "approved", without_answer: null },
        ],
      },
    ],
    [`POST ${at("/gate/visits/yes/move")}`]: () => [200, guest],
  });
  await screen.findByText(m.visitStatus.refused);
  expect(screen.queryByRole("button", { name: m.gate.letInOne("Ravi") })).toBeNull();
  await user.click(screen.getByRole("button", { name: m.gate.letInOne("Sam") }));
  await waitFor(() => expect(sent(`POST ${at("/gate/visits/yes/move")}`)).toEqual([{ to: "inside", reason: null }]));
});

test("a code brings up the expected visitor, and a wrong one says what to do", async () => {
  let answer: Answer = problem(404, "resource.not_found");
  const { sent, user } = open(<GateExpected />, {
    [GATE]: () => [200, board],
    [`POST ${at("/gate/code-checks")}`]: () => answer,
    [`POST ${at("/gate/passes/p1/enter")}`]: () => [201, guest],
  });
  await user.type(await screen.findByLabelText(m.gate.code), "048 213");
  await user.click(screen.getByRole("button", { name: m.gate.check }));
  expect(await screen.findByText(m.gate.codeUnknown)).toBeTruthy();
  answer = [200, expected];
  await user.click(screen.getByRole("button", { name: m.gate.check }));
  const sheet = await openSheet();
  await noFaults();
  await user.click(sheet.getByRole("button", { name: m.visitors.fewer }));
  await user.click(sheet.getByRole("button", { name: m.gate.letInOne("Meera") }));
  await waitFor(() =>
    expect(sent(`POST ${at("/gate/passes/p1/enter")}`)).toEqual([
      { gate_id: "main", people_count: 2, vehicle_number: null },
    ]),
  );
  expect(sent(`POST ${at("/gate/code-checks")}`)).toEqual([{ code: "048213" }, { code: "048213" }]);
});

test("a guard marks who left, and reports what happened", async () => {
  const inside = open(<GateInside />, {
    [GATE]: () => [200, { ...board, visits: [{ ...guest, status: "inside", entered_at: NOON }] }],
    [`POST ${at("/gate/visits/g1/move")}`]: () => [200, guest],
  });
  await inside.user.click(await screen.findByRole("button", { name: m.gate.leaveOne("Ravi") }));
  await waitFor(() => expect(inside.sent(`POST ${at("/gate/visits/g1/move")}`)).toEqual([{ to: "left", reason: null }]));

  const more = open(<GateMore />, {
    [GATE]: () => [200, board],
    [`GET ${at("/homes")}`]: () => [200, { items: [] }],
    [`GET ${at("/gate/incidents")}`]: () => [200, { items: [] }],
    [`POST ${at("/gate/incidents")}`]: () => [201, {}],
  });
  await more.user.click(await screen.findByRole("button", { name: m.gate.report }));
  const form = await openSheet();
  await more.user.type(form.getByLabelText(m.gate.describe), "The barrier is stuck");
  await more.user.click(form.getByRole("button", { name: m.gate.send }));
  await waitFor(() =>
    expect(more.sent(`POST ${at("/gate/incidents")}`)).toEqual([
      { kind: "stranger", gate_id: "main", description: "The barrier is stuck" },
    ]),
  );
});
