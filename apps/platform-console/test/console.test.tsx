import { createMemoryHistory } from "@tanstack/react-router";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { expect, test } from "vitest";

import { connect, createQueryClient, type Society } from "../src/app/api";
import { App } from "../src/app/app";
import { localPath, type Session, type SessionState } from "../src/app/session";
import { m } from "../src/i18n";

const ALL = ["platform.audit.read", "platform.society.create", "platform.society.manage", "platform.society.read"];

class FakeSession implements Session {
  private current: SessionState = "in";
  private listeners = new Set<() => void>();
  state = () => this.current;
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };
  token = () => "the-token";
  signIn = async () => this.become("in");
  signOut = async () => this.become("out");
  expire = () => this.become("expired");
  private become(state: SessionState) {
    this.current = state;
    this.listeners.forEach((listener) => listener());
  }
}

const green: Society = {
  society_id: "01900000-0000-7000-8000-00000000000a",
  name: "Green Park",
  organisation_type: "cooperative_housing_society",
  state_code: "MH",
  status: "onboarding",
  administrator_name: null,
  created_at: "2027-01-15T20:00:00Z",
  activated_at: null,
};

type Answer = [status: number, body: unknown];
type Handler = (request: Request) => Answer | Promise<Answer>;

const problem = (status: number, code: string, errors: unknown[] = []): Answer => [
  status,
  { type: `urn:hsp:problem:${code}`, title: code, status, code, request_id: "ref-1", errors },
];

function open(path: string, routes: Record<string, Handler>, permissions = ALL) {
  const calls: { route: string; request: Request; body: unknown }[] = [];
  const all: Record<string, Handler> = {
    "GET /me": () => [200, { display_name: "Meera", permissions }],
    "GET /activity": () => [200, { items: [], next_cursor: null }],
    "GET /societies": () => [200, { items: [green], next_cursor: null }],
    [`GET /societies/${green.society_id}`]: () => [200, green],
    ...routes,
  };
  const session = new FakeSession();
  const api = connect(session, async (request) => {
    const route = `${request.method} ${new URL(request.url).pathname.replace("/platform/v1", "")}`;
    const text = await request.clone().text();
    calls.push({ route, request, body: text ? JSON.parse(text) : null });
    const handler = all[route];
    if (!handler) throw new Error(`Unexpected request: ${route}`);
    const [status, body] = await handler(request);
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  });
  render(
    <App
      api={api}
      session={session}
      queries={createQueryClient()}
      history={createMemoryHistory({ initialEntries: [path] })}
    />,
  );
  return { calls, session, user: userEvent.setup() };
}

const SOCIETY = `/societies/${green.society_id}`;

test("the list shows societies and has no accessibility faults", async () => {
  const { calls } = open("/", {});
  const row = (await screen.findByRole("link", { name: "Green Park" })).closest("tr")!;
  // 20:00 in London is already the next day in India.
  expect(within(row).getByText(/16 Jan 2027/)).toBeTruthy();
  expect(within(row).getByText("Being set up")).toBeTruthy();
  expect(calls[0]!.request.headers.get("Authorization")).toBe("Bearer the-token");
  // jsdom draws nothing, so contrast cannot be judged here.
  const report = await axe.run(document.body, { rules: { "color-contrast": { enabled: false } } });
  expect(report.violations.map((violation) => violation.id)).toEqual([]);
});

test("more societies are loaded on request", async () => {
  const { user } = open("/", {
    "GET /societies": (request) =>
      new URL(request.url).searchParams.get("cursor") === "next"
        ? [200, { items: [{ ...green, society_id: "b", name: "Lake View" }], next_cursor: null }]
        : [200, { items: [green], next_cursor: "next" }],
  });
  await user.click(await screen.findByRole("button", { name: m.common.more }));
  expect(await screen.findByText("Lake View")).toBeTruthy();
  expect(screen.getByText("Green Park")).toBeTruthy();
  expect(screen.queryByRole("button", { name: m.common.more })).toBeNull();
});

test("an empty platform invites to register the first society", async () => {
  open("/", { "GET /societies": () => [200, { items: [], next_cursor: null }] });
  expect(await screen.findByText(m.societies.empty)).toBeTruthy();
  expect(screen.getAllByRole("link", { name: m.societies.register })).toHaveLength(1);
});

test("registering keeps one key for every attempt and then shows the society", async () => {
  let attempts = 0;
  const { calls, user } = open("/societies/new", {
    "POST /societies": () => (++attempts === 1 ? problem(503, "service.unavailable") : [201, green]),
  });
  await user.type(await screen.findByLabelText("Name"), "Green Park");
  await user.selectOptions(screen.getByLabelText("Type"), "cooperative_housing_society");
  await user.selectOptions(screen.getByLabelText("State"), "MH");
  await user.click(screen.getByRole("button", { name: m.societies.save }));
  expect((await screen.findByRole("alert")).textContent).toContain("ref-1");
  await user.click(screen.getByRole("button", { name: m.societies.save }));
  expect(await screen.findByRole("heading", { name: "Green Park" })).toBeTruthy();
  const sent = calls.filter((call) => call.route === "POST /societies");
  expect(new Set(sent.map((call) => call.request.headers.get("idempotency-key"))).size).toBe(1);
  expect(sent[1]!.body).toEqual({
    name: "Green Park",
    organisation_type: "cooperative_housing_society",
    state_code: "MH",
  });
});

test("a refused contact is explained at its field", async () => {
  const route = `POST ${SOCIETY}/invite-administrator`;
  const { calls, user } = open(SOCIETY, {
    [route]: () =>
      calls.filter((call) => call.route === route).length === 1
        ? problem(422, "request.invalid", [{ field: "body.contact", code: "phone_invalid", message: "x" }])
        : [200, { ...green, administrator_name: "Asha" }],
  });
  await user.click(await screen.findByRole("button", { name: m.administrator.invite }));
  await user.type(screen.getByLabelText("Name"), "Asha");
  const contact = screen.getByRole("textbox", { name: m.administrator.phone });
  await user.type(contact, "12345");
  await user.click(screen.getByRole("button", { name: m.administrator.send }));
  expect(await screen.findByText("This is not an Indian mobile number")).toBeTruthy();
  expect(contact.getAttribute("aria-invalid")).toBe("true");
  await user.click(screen.getByRole("button", { name: m.administrator.send }));
  expect(await screen.findByText("Asha was invited.")).toBeTruthy();
});

test("a society is started with a reason", async () => {
  const { calls, user } = open(SOCIETY, {
    [`POST ${SOCIETY}/activate`]: () => [200, { ...green, status: "active" }],
  });
  await user.click(await screen.findByRole("button", { name: m.change.activate }));
  const dialog = await screen.findByRole("dialog", { name: m.change.title.activate });
  expect(within(dialog).getByText(m.change.noAdministrator)).toBeTruthy();
  await user.type(within(dialog).getByLabelText(m.change.reason), "Offices filled");
  await user.click(within(dialog).getByRole("button", { name: m.change.activate }));
  expect(await screen.findByRole("button", { name: m.change.suspend })).toBeTruthy();
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(calls.find((call) => call.route.endsWith("/activate"))!.body).toEqual({ reason: "Offices filled" });
});

test("people see only what they may do", async () => {
  const { calls } = open(SOCIETY, {}, ["platform.society.create", "platform.society.read"]);
  expect(await screen.findByRole("button", { name: m.administrator.invite })).toBeTruthy();
  expect(screen.queryByRole("button", { name: m.change.activate })).toBeNull();
  expect(screen.queryByRole("link", { name: m.nav.activity })).toBeNull();
  expect(calls.some((call) => call.route === "GET /activity")).toBe(false);
});

test("somebody outside the team is told what to do", async () => {
  open("/", { "GET /me": () => problem(403, "platform.not_staff") });
  expect(await screen.findByText(m.signIn.notStaff)).toBeTruthy();
});

test("an ended session leads back to sign-in and forgets what was loaded", async () => {
  let ended = false;
  const { session, user } = open("/", {
    "GET /activity": () => (ended ? problem(401, "auth.not_signed_in") : [200, { items: [], next_cursor: null }]),
  });
  await screen.findByText("Green Park");
  ended = true;
  await user.click(screen.getByRole("link", { name: m.nav.activity }));
  expect(await screen.findByText(m.signIn.expired)).toBeTruthy();
  expect(session.state()).toBe("expired");
  expect(screen.queryByText("Meera")).toBeNull();
});

test("after sign-in only a path of this app is opened", () => {
  expect(localPath("/societies/new")).toBe("/societies/new");
  for (const bad of ["//evil.example", "https://evil.example", "/\\evil.example", undefined, 3]) {
    expect(localPath(bad)).toBe("/");
  }
});
