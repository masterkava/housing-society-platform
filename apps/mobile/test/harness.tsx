import {
  AppContext,
  connect,
  createQueryClient,
  SocietyScope,
  SocietySession,
  type TokenStore,
  useSessionState,
} from "@hsp/society-client";
import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import type { ReactNode } from "react";
import { SafeAreaProvider } from "react-native-safe-area-context";
import { expect } from "vitest";

import { Shell } from "../src/features/shell";

export type Answer = [status: number, body: unknown];
export type Handler = () => Answer;

export const LAKE = "01900000-0000-7000-8000-00000000000b";
export const at = (path: string) => `/societies/${LAKE}${path}`;
export const tokens = (refresh_token: string) => ({ access_token: "access", access_token_expires_in: 900, refresh_token });
export const problem = (status: number, code: string, errors: unknown[] = []): Answer => [
  status,
  { title: code, status, code, request_id: "ref", errors },
];
export const societies = { items: [{ society_id: LAKE, name: "Lake View", status: "active" }] };

export function open(page: ReactNode, routes: Record<string, Handler> = {}, kept: string | null = "kept") {
  const calls: { route: string; body: unknown; authorization: string | null; key: string | null }[] = [];
  const all: Record<string, Handler> = {
    "POST /auth/token-refreshes": () => [200, tokens("next")],
    "GET /me/societies": () => [200, societies],
    "GET /me/invitations": () => [200, { items: [] }],
    [`GET ${at("/capabilities")}`]: () => [200, { society_status: "active", permissions: [] }],
    [`GET ${at("/my-visitors")}`]: () => [200, { homes: [], open: [], passes: [] }],
    [`GET ${at("/my-helpers")}`]: () => [200, { homes: [], helpers: [] }],
    [`GET ${at("/my-tenant-applications")}`]: () => [200, { items: [] }],
    [`GET ${at("/my-complaints")}`]: () => [200, { items: [], next_cursor: null }],
    [`GET ${at("/my-complaint-work")}`]: () => [200, { items: [], next_cursor: null }],
    [`GET ${at("/my-notices")}`]: () => [200, { items: [], next_cursor: null }],
    [`GET ${at("/my-alert-choices")}`]: () => [200, { items: [] }],
    [`GET ${at("/my-notifications")}`]: () => [200, { items: [], unread: 0, next_cursor: null }],
    [`GET ${at("/privacy-notice")}`]: () => [200, { version: 1, seen_at: "2026-12-01T04:30:00Z", deleted_after: [] }],
    ...routes,
  };
  const send = async (request: Request) => {
    const route = `${request.method} ${new URL(request.url).pathname.replace("/api/v1", "")}`;
    const text = await request.clone().text();
    calls.push({
      route,
      body: text ? JSON.parse(text) : null,
      authorization: request.headers.get("Authorization"),
      key: request.headers.get("Idempotency-Key"),
    });
    const handler = all[route];
    if (!handler) throw new Error(`Unexpected request: ${route}`);
    const [status, body] = handler();
    return new Response(body === null ? null : JSON.stringify(body), { status });
  };
  const store: TokenStore = {
    read: async () => kept,
    write: async (token) => {
      kept = token;
    },
  };
  const session = new SocietySession({ baseUrl: "https://society.example", store, send });
  const api = connect(session, "https://society.example", send);
  void session.resume();
  const App = () => (
    <Shell ready api={api} session={session} state={useSessionState(session)}>
      <SocietyScope societyId={LAKE}>{page}</SocietyScope>
    </Shell>
  );
  const metrics = { frame: { x: 0, y: 0, width: 390, height: 800 }, insets: { top: 0, left: 0, right: 0, bottom: 0 } };
  const view = render(
    <SafeAreaProvider initialMetrics={metrics}>
      <QueryClientProvider client={createQueryClient()}>
        <AppContext api={api} session={session}>
          <App />
        </AppContext>
      </QueryClientProvider>
    </SafeAreaProvider>,
  );
  const sent = (route: string) => calls.filter((call) => call.route === route).map((call) => call.body);
  return { calls, close: view.unmount, sent, session, user: userEvent.setup(), kept: () => kept };
}

export const noFaults = async () => {
  // The page around a screen belongs to the phone, and jsdom draws nothing to judge contrast by.
  const off = { enabled: false };
  const report = await axe.run(document.body, {
    rules: { "color-contrast": off, region: off, "landmark-one-main": off, "page-has-heading-one": off },
  });
  expect(report.violations.map((violation) => violation.id)).toEqual([]);
};

/** A sheet counts as open once it has slid in, and nothing slides in jsdom. */
export async function openSheet() {
  const sheet = await waitFor(() => {
    const found = document.querySelector("[aria-modal=true]");
    expect(found).toBeTruthy();
    return found!;
  });
  // The moving part is one of the elements around it, and it ignores its children's events.
  for (let around = sheet.parentElement; around; around = around.parentElement)
    for (const name of ["animationend", "webkitAnimationEnd"])
      fireEvent(around, new Event(name, { bubbles: true }));
  return within(await screen.findByRole("dialog"));
}
