import { createMemoryHistory } from "@tanstack/react-router";
import { render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { expect } from "vitest";

import { connect, createQueryClient } from "../src/app/api";
import { App } from "../src/app/app";
import { WebSession } from "../src/app/session";

export type Answer = [status: number, body: unknown];
export type Handler = (request: Request) => Answer | Promise<Answer>;

export const GREEN = "01900000-0000-7000-8000-00000000000a";
export const LAKE = "01900000-0000-7000-8000-00000000000b";
export const TOWER = "01900000-0000-7000-8000-0000000000a1";
export const at = (path: string, society = GREEN) => `/societies/${society}${path}`;

export const MANAGER = [
  "society.profile.read",
  "society.profile.update",
  "society.structure.read",
  "society.structure.manage",
];
export const tokens = { access_token: "the-token", access_token_expires_in: 900, refresh_token: null };
export const tower = { id: TOWER, kind: "tower", name: "Tower A", parent_id: null, has_lift: true, unit_count: 3, version: 1 };
export const unit = (label: string, floor_label: string) => ({
  id: `unit-${label}`,
  label,
  kind: "flat",
  node_id: TOWER,
  floor_label,
  ended_on: null,
  version: 1,
});
export const profile = {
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

export const problem = (status: number, code: string, errors: unknown[] = []): Answer => [
  status,
  { type: `urn:hsp:problem:${code}`, title: code, status, code, request_id: "ref-1", errors },
];

export function open(path: string, routes: Record<string, Handler> = {}, permissions = MANAGER) {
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

export const noFaults = async () => {
  // jsdom draws nothing, so contrast cannot be judged here.
  const report = await axe.run(document.body, { rules: { "color-contrast": { enabled: false } } });
  expect(report.violations.map((violation) => violation.id)).toEqual([]);
};
