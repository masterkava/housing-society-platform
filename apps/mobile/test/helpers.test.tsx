import { screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";

import { GatePlace } from "../src/features/gate";
import { GateHelpers } from "../src/features/gate-helpers";
import { DailyHelp, HelperQuestions, OneHelper } from "../src/features/helpers";
import { m } from "../src/i18n";
import { at, LAKE, noFaults, open, openSheet, problem, type Answer } from "./harness";
import { went } from "./setup";

const NOW = "2027-01-15T06:30:00Z"; // Noon in India
beforeEach(() => {
  vi.useFakeTimers({ now: new Date(NOW), toFake: ["Date"] });
  return () => void vi.useRealTimers();
});

const stay = { entered_at: "2027-01-15T02:45:00Z", left_at: null as string | null, exit_missed: false };
const sunita = {
  id: "l1", occupancy_id: "occ", unit_label: "A-902", number: "48213", name: "Sunita", kind: "maid", status: "active",
  tell: true, since: "2026-12-10T05:00:00Z", until: null, latest: stay,
}; // prettier-ignore
const homes = [{ occupancy_id: "occ", unit_label: "A-902" }];
const MINE = `GET ${at("/my-helpers")}`;

// At home

test("a home sees who is here, and adds somebody new with a number to pass on", async () => {
  const ramesh = { ...sunita, id: "l2", name: "Ramesh", kind: "driver", number: "70456", latest: null };
  const { sent, user } = open(<DailyHelp />, {
    [MINE]: () => [200, { homes, helpers: [sunita, { ...ramesh, latest: { ...stay, left_at: "2027-01-14T05:30:00Z" } }] }],
    [`POST ${at("/occupancies/occ/helpers")}`]: () => [201, ramesh],
  });
  expect(await screen.findByText(new RegExp(m.helpers.here("8:15")))).toBeTruthy();
  expect(screen.getByText(/Left: Yesterday, 11:00/)).toBeTruthy();
  await noFaults();
  await user.click(screen.getByRole("link", { name: m.helpers.open("Sunita") }));
  expect(went).toEqual([{ pathname: "/s/[societyId]/helpers/[linkId]", params: { societyId: LAKE, linkId: "l1" } }]);

  await user.click(screen.getByRole("button", { name: m.helpers.add }));
  const form = await openSheet();
  await noFaults();
  await user.type(form.getByLabelText(m.helpers.name), "Ramesh ");
  await user.click(form.getByRole("radio", { name: m.helperKind.driver }));
  await user.click(form.getByRole("button", { name: m.common.add }));
  expect(await screen.findByText("70456")).toBeTruthy();
  expect(sent(`POST ${at("/occupancies/occ/helpers")}`)).toEqual([{ name: "Ramesh", kind: "driver" }]);
});

test("somebody who works next door is found by their number and shown before they are added", async () => {
  let answer: Answer = problem(404, "resource.not_found");
  const { sent, user } = open(<DailyHelp />, {
    [MINE]: () => [200, { homes, helpers: [] }],
    [`POST ${at("/helper-checks")}`]: () => answer,
    [`POST ${at("/occupancies/occ/helper-links")}`]: () => problem(409, "visitors.helper_known"),
  });
  await user.click(await screen.findByRole("button", { name: m.helpers.add }));
  const form = await openSheet();
  await user.click(form.getByRole("radio", { name: m.helpers.known }));
  await user.type(form.getByLabelText(m.helpers.number), "48 21 39");
  await user.click(form.getByRole("button", { name: m.helpers.find }));
  expect(await form.findByText(m.helpers.unknown)).toBeTruthy();
  expect(form.queryByRole("button", { name: m.common.add })).toBeNull();
  answer = [200, { name: "Sunita", kind: "maid" }];
  await user.click(form.getByRole("button", { name: m.helpers.find }));
  await form.findByText(m.helpers.isIt("Sunita", m.helperKind.maid));
  await user.click(form.getByRole("button", { name: m.common.add }));
  expect(await form.findByText(m.errors["visitors.helper_known"]!)).toBeTruthy();
  expect(sent(`POST ${at("/occupancies/occ/helper-links")}`)).toEqual([{ number: "48213" }]);
});

test("the office asks, and the home answers", async () => {
  let helpers: unknown[] = [{ ...sunita, status: "proposed", since: null, latest: null }, { ...sunita, id: "l2" }];
  const { sent, user } = open(<HelperQuestions />, {
    [MINE]: () => [200, { homes, helpers }],
    [`POST ${at("/helper-links/l1/answer")}`]: () => {
      helpers = [];
      return [204, null];
    },
  });
  await screen.findByText(m.helpers.ask("Sunita"));
  await noFaults();
  await user.click(screen.getByRole("button", { name: `${m.helpers.no}: Sunita` }));
  await waitFor(() => expect(screen.queryByText(m.helpers.ask("Sunita"))).toBeNull());
  expect(sent(`POST ${at("/helper-links/l1/answer")}`)).toEqual([{ works_here: false }]);
});

test("a home looks up the days of a month, turns messages off and ends the work", async () => {
  const days = [
    { day: "2027-01-04", stays: [{ ...stay, entered_at: "2027-01-04T02:45:00Z", exit_missed: true }] },
    {
      day: "2027-01-15",
      stays: [{ ...stay, entered_at: "2027-01-15T01:30:00Z", left_at: "2027-01-15T02:00:00Z" }, stay],
    },
  ];
  const { calls, sent, user } = open(<OneHelper linkId="l1" />, {
    [MINE]: () => [200, { homes, helpers: [sunita] }],
    [`GET ${at("/helper-links/l1/attendance")}`]: () => [200, { helper: sunita, month: "2027-01", days }],
    [`PUT ${at("/helper-links/l1/messages")}`]: () => [204, null],
    [`POST ${at("/helper-links/l1/end")}`]: () => [204, null],
  });
  expect(await screen.findByText(m.helpers.days(2))).toBeTruthy();
  expect(screen.getByText(/8:15.*exit not written down/)).toBeTruthy();
  expect(screen.getByText(/7:00.* to 7:30.*8:15.*still here/s)).toBeTruthy();
  await noFaults();
  // Nothing lies ahead, and nothing before they began.
  expect(screen.queryByRole("button", { name: m.helpers.later })).toBeNull();
  await user.click(screen.getByRole("button", { name: m.helpers.earlier }));
  await screen.findByText("December 2026");
  expect(screen.queryByRole("button", { name: m.helpers.earlier })).toBeNull();
  await user.click(screen.getByRole("button", { name: m.helpers.later }));

  await user.click(screen.getByRole("switch", { name: m.helpers.tell }));
  await waitFor(() => expect(sent(`PUT ${at("/helper-links/l1/messages")}`)).toEqual([{ tell: false }]));
  await user.click(screen.getByRole("button", { name: m.helpers.stop("Sunita") }));
  const sheet = await openSheet();
  await user.click(sheet.getByRole("button", { name: m.helpers.stop("Sunita") }));
  await waitFor(() => expect(calls.some((call) => call.route === `POST ${at("/helper-links/l1/end")}`)).toBe(true));
});

// At the gate

const one = { id: "h1", number: "48213", name: "Sunita", kind: "maid", flats: ["A-902, Tower A"], entered_at: null as string | null, left_at: null };
const LIST = `GET ${at("/gate/helpers")}`;
const board = { now: NOW, gates: [{ id: "main", name: "Main gate" }], visits: [], expected: [] };
const atGate = <GatePlace><GateHelpers /></GatePlace>; // prettier-ignore

test("one tap lets a helper in and one lets them out", async () => {
  let inside: (typeof one)[] = [];
  let refusals = 1;
  const { calls, sent, user } = open(atGate, {
    [`GET ${at("/gate")}`]: () => [200, board],
    [LIST]: () => [200, { now: NOW, inside, others: inside.length ? [] : [one], more: !inside.length }],
    [`POST ${at("/gate/helpers/h1/enter")}`]: () => {
      if (refusals-- > 0) return problem(503, "service.unavailable");
      inside = [{ ...one, entered_at: NOW }];
      return [200, inside[0]];
    },
    [`POST ${at("/gate/helpers/h1/leave")}`]: () => {
      inside = [];
      return [200, one];
    },
  });
  const enter = () => screen.findByRole("button", { name: m.gateHelp.enterOne("Sunita") });
  await user.click(await enter());
  await screen.findByText(m.errors["service.unavailable"]!);
  expect(screen.getByText(m.gateHelp.more)).toBeTruthy();
  await noFaults();
  await user.click(await enter());
  await user.click(await screen.findByRole("button", { name: m.gateHelp.leaveOne("Sunita") }));
  await user.click(await enter());
  await screen.findByRole("button", { name: m.gateHelp.leaveOne("Sunita") });
  expect(sent(`POST ${at("/gate/helpers/h1/leave")}`)).toEqual([{ seen: true }]);
  const keys = calls.filter((call) => call.route.endsWith("/enter")).map((call) => call.key);
  // The repeated tap is the same visit, and coming back later is another.
  expect(keys[1]).toBe(keys[0]);
  expect(keys[2]).not.toBe(keys[0]);
});

test("a forgotten exit is asked about and gets no invented time", async () => {
  const old = { ...one, entered_at: "2027-01-14T02:45:00Z" };
  const { sent, user } = open(atGate, {
    [`GET ${at("/gate")}`]: () => [200, board],
    [LIST]: () => [200, { now: NOW, inside: [old], others: [], more: false }],
    [`POST ${at("/gate/helpers/h1/leave")}`]: () => [200, one],
  });
  await user.click(await screen.findByRole("button", { name: m.gateHelp.oldOne("Sunita") }));
  const sheet = await openSheet();
  await noFaults();
  expect(sheet.getByRole("button", { name: m.gateHelp.again })).toBeTruthy();
  await user.click(sheet.getByRole("button", { name: m.gateHelp.before }));
  await waitFor(() => expect(sent(`POST ${at("/gate/helpers/h1/leave")}`)).toEqual([{ seen: false }]));
});

test("a guard who finds nobody is told what to do", async () => {
  open(atGate, {
    [`GET ${at("/gate")}`]: () => [200, board],
    [LIST]: () => [200, { now: NOW, inside: [], others: [], more: false }],
  });
  expect(await screen.findByText(m.gateHelp.noneHelp)).toBeTruthy();
});
