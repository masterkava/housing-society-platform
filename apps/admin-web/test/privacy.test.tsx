import { screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { m } from "../src/i18n";
import { at, GREEN, type Handler, noFaults, open, problem } from "./harness";

const OFFICE = ["privacy.consent.read", "privacy.deletion.read", "privacy.deletion.stop"];
const SECRETARY = [...OFFICE, "privacy.deletion.propose"];
const CHAIRMAN = [...OFFICE, "privacy.deletion.approve"];
const ADVICE = "Advocate Example, letter of 2 January";

const kind = (over: object = {}) => ({
  kind: "visitors", suggested_days: 365, active: null, proposed: null, counted_days: 365, older: 1240, ...over,
}); // prettier-ignore
const proposed = {
  id: "rule", days: 400, advice: ADVICE, proposed_by: "Farah Khan", proposed_by_me: false, proposed_at: "2027-01-15T05:00:00Z",
}; // prettier-ignore
const active = {
  id: "rule", days: 400, advice: ADVICE, proposed_by: "Farah Khan", decided_by: "Devan Shah",
  decided_at: "2027-01-15T05:00:00Z", next_round_at: "2027-01-16T21:00:00Z", last_round_at: null,
}; // prettier-ignore
const rules = (...items: object[]) => ({ least_days: 365, most_days: 3650, items });

const base = (items: object, over: Record<string, Handler> = {}): Record<string, Handler> => ({
  [`GET ${at("/deletion-rules")}`]: () => [200, items],
  [`GET ${at("/deletion-runs")}`]: () => [200, { items: [], next_cursor: null }],
  [`GET ${at("/consent-records")}`]: () => [200, { items: [], next_cursor: null, notice_version: 1, people: 40, informed: 12 }],
  ...over,
});
const dialog = () => within(screen.getByRole("dialog"));
const name = m.oldKind.visitors;

test("deletion is off at first, and a period is proposed with the lawyer's word", async () => {
  const { calls, user } = open(`/s/${GREEN}/privacy`, base(rules(kind(), kind({ kind: "messages", older: 0 })), {
    [`POST ${at("/deletion-rules")}`]: () => [201, rules(kind({ proposed: { ...proposed, proposed_by_me: true } }))],
  }), SECRETARY); // prettier-ignore
  expect(await screen.findByText(m.privacy.off)).toBeTruthy();
  expect(screen.getByText(m.privacy.older(1240, 365))).toBeTruthy();
  expect(screen.getByText(m.privacy.older(0, 365))).toBeTruthy();
  expect(await screen.findByText(m.privacy.informed(12, 40))).toBeTruthy();
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.privacy.proposeOne(name) }));
  const days = dialog().getByLabelText(m.privacy.period) as HTMLInputElement;
  expect([days.value, days.min]).toEqual(["365", "365"]);
  await user.clear(days);
  await user.type(days, "400");
  await user.type(dialog().getByLabelText(m.privacy.advice), ADVICE);
  await noFaults();
  await user.click(dialog().getByRole("button", { name: m.privacy.propose }));
  await waitFor(() =>
    expect(calls.find((call) => call.route === `POST ${at("/deletion-rules")}`)?.body).toEqual({
      kind: "visitors", days: 400, advice: ADVICE,
    }),
  ); // prettier-ignore
});

test("the chairman sees what would go before approving", async () => {
  const { calls, user } = open(`/s/${GREEN}/privacy`, base(rules(kind({ proposed, counted_days: 400, older: 1 })), {
    [`POST ${at("/deletion-rules/rule/approve")}`]: () => [200, rules(kind({ active }))],
  }), CHAIRMAN); // prettier-ignore
  await user.click(await screen.findByRole("button", { name: m.privacy.approveOne(name) }));
  expect(dialog().getByText(m.privacy.older(1, 400))).toBeTruthy();
  expect(dialog().getByText(m.privacy.approveHelp)).toBeTruthy();
  await noFaults();
  await user.click(dialog().getByRole("button", { name: m.privacy.approve }));
  await waitFor(() => expect(calls.some((call) => call.route.endsWith("/approve"))).toBe(true));
  expect(screen.queryByRole("button", { name: m.privacy.proposeOne(name) })).toBeNull();
});

test("nobody decides about what they proposed themselves", async () => {
  open(`/s/${GREEN}/privacy`, base(rules(kind({ proposed: { ...proposed, proposed_by_me: true } }))), [...SECRETARY, ...CHAIRMAN]);
  expect(await screen.findByText(m.privacy.proposedByMe(400))).toBeTruthy();
  expect(screen.queryByRole("button", { name: m.privacy.approveOne(name) })).toBeNull();
});

test("anybody in the office stops it with a reason, and sees what went", async () => {
  const run = { id: "r1", kind: "visitors", on_day: "2027-01-17", older_than: "2025-12-13T21:00:00Z", removed: 1240 };
  const seen = { id: "c1", name: "Asha Rao", purpose: "contact_sharing", decision: "withdrawn", wording_version: 1, at: "2027-01-15T05:00:00Z" };
  const { calls, user } = open(`/s/${GREEN}/privacy`, base(rules(kind({ active })), {
    [`GET ${at("/deletion-runs")}`]: () => [200, { items: [run], next_cursor: null }],
    [`GET ${at("/consent-records")}`]: () => [200, { items: [seen], next_cursor: null, notice_version: 1, people: 1, informed: 0 }],
    [`POST ${at("/deletion-rules/rule/stop")}`]: () => problem(409, "privacy.not_open"),
  }), OFFICE); // prettier-ignore
  expect(await screen.findByRole("cell", { name: "1,240" })).toBeTruthy();
  expect(await screen.findByText(m.privacy.decisions.contact_sharing.withdrawn)).toBeTruthy();
  expect(screen.queryByText(m.privacy.off)).toBeNull();
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.privacy.stopOne(name) }));
  await user.type(dialog().getByLabelText(m.common.reason), "Police asked");
  await user.click(dialog().getByRole("button", { name: m.privacy.stop }));
  expect(await dialog().findByText(m.errors["privacy.not_open"]!)).toBeTruthy();
  expect(calls.at(-1)?.body).toEqual({ reason: "Police asked" });
});

test("whoever may only see one part gets only that", async () => {
  const { calls } = open(`/s/${GREEN}/privacy`, base(rules(kind())), ["privacy.consent.read"]);
  await screen.findByText(m.privacy.noConsents);
  expect(calls.some((call) => call.route.includes("deletion"))).toBe(false);
});
