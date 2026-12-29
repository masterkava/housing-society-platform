import { createMemoryHistory } from "@tanstack/react-router";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { expect, test } from "vitest";

import { connect, createQueryClient } from "../src/app/api";
import { App } from "../src/app/app";
import { WebSession } from "../src/app/session";
import { planFlats, suggestPrefix } from "../src/features/add-flats";
import { m } from "../src/i18n";

type Answer = [status: number, body: unknown];
type Handler = (request: Request) => Answer | Promise<Answer>;

const GREEN = "01900000-0000-7000-8000-00000000000a";
const LAKE = "01900000-0000-7000-8000-00000000000b";
const TOWER = "01900000-0000-7000-8000-0000000000a1";
const at = (path: string, society = GREEN) => `/societies/${society}${path}`;

const MANAGER = [
  "society.profile.read",
  "society.profile.update",
  "society.structure.read",
  "society.structure.manage",
];
const tokens = { access_token: "the-token", access_token_expires_in: 900, refresh_token: null };
const tower = { id: TOWER, kind: "tower", name: "Tower A", parent_id: null, has_lift: true, unit_count: 3, version: 1 };
const unit = (label: string, floor_label: string) => ({
  id: `unit-${label}`,
  label,
  kind: "flat",
  node_id: TOWER,
  floor_label,
  ended_on: null,
  version: 1,
});
const profile = {
  name: "Green Park",
  organisation_type: "cooperative_housing_society",
  state_code: "MH",
  details: null,
  jurisdiction: {
    member_classes: ["member", "joint"],
    issues_share_certificates: true,
    first_holder_votes: true,
    transfer_needs_clear_dues: true,
    confirmed_by_lawyer: false,
  },
};

const problem = (status: number, code: string, errors: unknown[] = []): Answer => [
  status,
  { type: `urn:hsp:problem:${code}`, title: code, status, code, request_id: "ref-1", errors },
];

function open(path: string, routes: Record<string, Handler> = {}, permissions = MANAGER) {
  const calls: { route: string; request: Request; body: unknown }[] = [];
  const all: Record<string, Handler> = {
    "POST /auth/token-refreshes": () => [200, tokens],
    "POST /auth/sign-outs": () => [204, null],
    "GET /me/invitations": () => [200, { items: [] }],
    "GET /me/societies": () => [
      200,
      {
        items: [
          { society_id: GREEN, name: "Green Park", status: "active" },
          { society_id: LAKE, name: "Lake View", status: "onboarding" },
        ],
      },
    ],
    [`GET ${at("/capabilities")}`]: () => [200, { society_status: "active", permissions }],
    [`GET ${at("/profile")}`]: () => [200, profile],
    [`GET ${at("/structure-nodes")}`]: () => [200, { items: [tower] }],
    [`GET ${at("/units")}`]: () => [
      200,
      { items: [unit("A-101", "1"), unit("A-201", "2"), unit("A-001", "Ground")], next_cursor: null },
    ],
    ...routes,
  };
  const send = async (request: Request) => {
    const route = `${request.method} ${new URL(request.url).pathname.replace("/api/v1", "")}`;
    const text = await request.clone().text();
    calls.push({ route, request, body: text ? JSON.parse(text) : null });
    const handler = all[route];
    if (!handler) throw new Error(`Unexpected request: ${route}`);
    const [status, body] = await handler(request);
    return new Response(body === null ? null : JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  };
  const session = new WebSession(send);
  void session.resume();
  render(
    <App
      api={connect(session, send)}
      session={session}
      queries={createQueryClient()}
      history={createMemoryHistory({ initialEntries: [path] })}
    />,
  );
  return { calls, session, user: userEvent.setup() };
}

const noFaults = async () => {
  // jsdom draws nothing, so contrast cannot be judged here.
  const report = await axe.run(document.body, { rules: { "color-contrast": { enabled: false } } });
  expect(report.violations.map((violation) => violation.id)).toEqual([]);
};

test("signing in with a code leads to the societies of this person", async () => {
  const { calls, user } = open("/", {
    "POST /auth/token-refreshes": () => problem(401, "auth.session_ended"),
    "POST /auth/codes": () => [202, { challenge_id: "challenge-1" }],
    "POST /auth/code-sign-ins": () => [200, tokens],
  });
  await user.type(await screen.findByLabelText(m.signIn.contact), " asha@example.com");
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.signIn.send }));
  await user.type(await screen.findByLabelText(m.signIn.code), "123456");
  await user.click(screen.getByRole("button", { name: m.signIn.enter }));
  expect(await screen.findByRole("link", { name: /Green Park/ })).toBeTruthy();
  expect(calls.find((call) => call.route === "POST /auth/codes")!.body).toEqual({
    kind: "email",
    value: "asha@example.com",
  });
  const list = calls.find((call) => call.route === "GET /me/societies")!;
  expect(list.request.headers.get("Authorization")).toBe("Bearer the-token");
  await noFaults();
});

test("an ended session returns to the sign-in page and shows nothing of the last person", async () => {
  open("/", { "GET /me/societies": () => problem(401, "auth.not_signed_in") });
  expect(await screen.findByText(m.signIn.expired)).toBeTruthy();
  expect(screen.queryByText("Green Park")).toBeNull();
});

test("a wish for a fresh second factor does not end the session", async () => {
  const { session } = open("/", { "GET /me/societies": () => problem(401, "auth.step_up_needed") });
  await screen.findByRole("alert", {}, { timeout: 5000 });
  expect(session.state()).toBe("in");
});

test("several requests share one renewal of the token", async () => {
  const { calls } = open(`/s/${GREEN}`);
  await screen.findByRole("heading", { name: "Green Park" });
  expect(calls.filter((call) => call.route === "POST /auth/token-refreshes")).toHaveLength(1);
});

test("the building is drawn with the top floor first", async () => {
  open(`/s/${GREEN}/buildings`);
  const facade = (await screen.findByRole("link", { name: "A-201" })).closest("ol")!;
  expect(within(facade).getAllByRole("link").map((link) => link.textContent)).toEqual(["A-201", "A-101", "A-001"]);
  await noFaults();
});

test("a person who may only look sees no buttons to change the buildings", async () => {
  open(`/s/${GREEN}/buildings`, {}, ["society.structure.read"]);
  await screen.findByRole("link", { name: "A-201" });
  expect(screen.queryByRole("button", { name: m.addFlats.open })).toBeNull();
  expect(screen.queryByRole("button", { name: m.buildings.addNode })).toBeNull();
});

test("a society that is not theirs shows nothing and says so", async () => {
  open(`/s/${LAKE}/buildings`, { [`GET ${at("/capabilities", LAKE)}`]: () => problem(404, "resource.not_found") });
  expect(await screen.findByText(m.societies.unknown)).toBeTruthy();
});

test("whole floors are added at once, and a taken number is explained", async () => {
  let attempts = 0;
  const { calls, user } = open(`/s/${GREEN}/buildings`, {
    [`POST ${at("/units")}`]: () =>
      ++attempts === 1 ? problem(409, "unit.label_taken") : [201, { items: [] }],
  });
  await user.click(await screen.findByRole("button", { name: m.addFlats.open }));
  const dialog = within(screen.getByRole("dialog"));
  await user.click(dialog.getByRole("button", { name: m.addFlats.save(16) }));
  expect(await dialog.findByRole("alert")).toBeTruthy();
  await user.click(dialog.getByRole("button", { name: m.addFlats.save(16) }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  const sent = calls.filter((call) => call.route === `POST ${at("/units")}`).at(-1)!;
  expect((sent.body as { items: unknown[] }).items[0]).toEqual({
    label: "A-101",
    kind: "flat",
    node_id: TOWER,
    floor_label: "1",
  });
});

test("the plan numbers the ground floor from 001 and stops at the most one request takes", () => {
  const plan = { prefix: "B-", from: 0, to: 1, perFloor: 2, kind: "flat" } as const;
  expect(planFlats(plan, TOWER).map((flat) => flat.label)).toEqual(["B-001", "B-002", "B-101", "B-102"]);
  expect(planFlats({ ...plan, to: Number.NaN }, TOWER)).toEqual([]);
  expect(planFlats({ ...plan, to: 99, perFloor: 40 }, TOWER).length).toBeLessThan(400);
  expect([suggestPrefix("Tower A"), suggestPrefix("East wing")]).toEqual(["A-", ""]);
});

test("the details are saved with empty entries as no value", async () => {
  const { calls, user } = open(`/s/${GREEN}/settings`, {
    [`PUT ${at("/profile")}`]: () => problem(422, "request.invalid", [{ field: "body.pan", code: "pattern", message: "x" }]),
  });
  await user.type(await screen.findByLabelText(m.settings.pan), "WRONG");
  await user.click(screen.getByRole("button", { name: m.common.save }));
  await waitFor(() => expect(screen.getByLabelText(m.settings.pan).getAttribute("aria-invalid")).toBe("true"));
  expect(calls.at(-1)!.body).toMatchObject({ version: null, legal_name: "Green Park", address: null, pan: "WRONG" });
  await noFaults();
});
