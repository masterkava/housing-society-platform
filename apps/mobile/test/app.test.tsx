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
import { expect, test } from "vitest";

import { Homes } from "../src/features/home";
import { NewTenant, OneApplication } from "../src/features/letting";
import { Me } from "../src/features/me";
import { Shell } from "../src/features/shell";
import { Societies } from "../src/features/societies";
import { Society } from "../src/features/society";
import { m } from "../src/i18n";
import { apiAddress } from "../src/services/address";
import { went } from "./setup";

type Answer = [status: number, body: unknown];
type Handler = () => Answer;

const LAKE = "01900000-0000-7000-8000-00000000000b";
const at = (path: string) => `/societies/${LAKE}${path}`;
const tokens = (refresh_token: string) => ({ access_token: "access", access_token_expires_in: 900, refresh_token });
const problem = (status: number, code: string, errors: unknown[] = []): Answer => [
  status,
  { title: code, status, code, request_id: "ref", errors },
];
const societies = { items: [{ society_id: LAKE, name: "Lake View", status: "active" }] };

function open(page: ReactNode, routes: Record<string, Handler> = {}, kept: string | null = "kept") {
  const calls: { route: string; body: unknown; authorization: string | null }[] = [];
  const all: Record<string, Handler> = {
    "POST /auth/token-refreshes": () => [200, tokens("next")],
    "GET /me/societies": () => [200, societies],
    "GET /me/invitations": () => [200, { items: [] }],
    [`GET ${at("/my-tenant-applications")}`]: () => [200, { items: [] }],
    ...routes,
  };
  const send = async (request: Request) => {
    const route = `${request.method} ${new URL(request.url).pathname.replace("/api/v1", "")}`;
    const text = await request.clone().text();
    calls.push({ route, body: text ? JSON.parse(text) : null, authorization: request.headers.get("Authorization") });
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
  render(
    <SafeAreaProvider initialMetrics={metrics}>
      <QueryClientProvider client={createQueryClient()}>
        <AppContext api={api} session={session}>
          <App />
        </AppContext>
      </QueryClientProvider>
    </SafeAreaProvider>,
  );
  const sent = (route: string) => calls.filter((call) => call.route === route).map((call) => call.body);
  return { calls, sent, session, user: userEvent.setup(), kept: () => kept };
}

const noFaults = async () => {
  // The page around a screen belongs to the phone, and jsdom draws nothing to judge contrast by.
  const off = { enabled: false };
  const report = await axe.run(document.body, {
    rules: { "color-contrast": off, region: off, "landmark-one-main": off, "page-has-heading-one": off },
  });
  expect(report.violations.map((violation) => violation.id)).toEqual([]);
};

/** A sheet counts as open once it has slid in, and nothing slides in jsdom. */
async function openSheet() {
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

const asha = { id: "asha", display_name: "Asha Rao", occupant_id: "o1", relationship: "primary", since: null, until: null, is_me: true };
const bimal = { ...asha, id: "bimal", display_name: "Bimal Rao", occupant_id: "o2", relationship: "spouse", is_me: false };
const household = {
  id: "occ", kind: "owner", household: 1, primary: asha, children_count: 1, since: "2020-01-01", until: null,
  end_reason: null, lease: null, occupants: [asha, bimal],
  vehicles: [{ id: "v1", kind: "car", registration_number: "MH12AB1234", until: null }], delegations: [],
};
const home = {
  unit_id: "u1", unit_label: "A-902", building: "Tower A", floor_label: "9", acting_for: null, ownership: null,
  household, let_to: null, parking: ["P-1"], may_as_owner: [],
  may_at_home: ["property.household.manage", "property.vehicle.manage", "property.delegation.manage"],
};
const owned = {
  ...home, unit_id: "u2", unit_label: "B-104", household: null, parking: [], may_at_home: [],
  may_as_owner: ["residency.application.create", "residency.application.confirm"],
  ownership: { since: "2020-01-01", owners: [{ id: "asha", display_name: "Asha Rao", numerator: 1, denominator: 3 }] },
};
const homes = (...items: unknown[]): Record<string, Handler> => ({ [`GET ${at("/homes")}`]: () => [200, { items }] });

test("signing in keeps the refresh token and opens the app", async () => {
  const { sent, kept, user } = open(
    <Societies open={() => {}} />,
    {
      "POST /auth/codes": () => [202, { challenge_id: "challenge" }],
      "POST /auth/code-sign-ins": () => [200, tokens("first")],
    },
    null,
  );
  await user.type(await screen.findByLabelText(m.signIn.contact), "98200 12345");
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.signIn.send }));
  await user.type(await screen.findByLabelText(m.signIn.code), "123456");
  await user.click(screen.getByRole("button", { name: m.signIn.enter }));
  expect(await screen.findByRole("link", { name: "Lake View" })).toBeTruthy();
  expect(sent("POST /auth/codes")).toEqual([{ kind: "phone", value: "98200 12345" }]);
  expect(sent("POST /auth/code-sign-ins")).toMatchObject([{ client: "mobile" }]);
  expect(kept()).toBe("first");
});

test("an ended session goes back to the sign-in and shows nothing of the last person", async () => {
  open(<Homes />, { [`GET ${at("/homes")}`]: () => problem(401, "auth.not_signed_in") });
  expect(await screen.findByText(m.signIn.expired)).toBeTruthy();
  expect(screen.queryByText("Lake View")).toBeNull();
});

test("the home comes before the flats that somebody only owns", async () => {
  open(<Homes />, homes(owned, home));
  await screen.findByRole("heading", { name: "A-902" });
  const flats = screen.getAllByRole("heading", { level: 1 }).map((heading) => heading.textContent);
  expect(flats).toEqual(["A-902", "B-104"]);
  for (const text of ["Bimal Rao", m.home.children(1), "MH12AB1234", "P-1", "1/3"])
    expect(screen.getByText(text)).toBeTruthy();
  await noFaults();
});

test("whoever may not manage a home sees no way to change it", async () => {
  open(<Homes />, homes({ ...home, may_at_home: [] }));
  await screen.findByText("Bimal Rao");
  expect(screen.queryAllByRole("button")).toEqual([]);
});

test("an adult is added, and a wrong number is explained", async () => {
  const { sent, user } = open(<Homes />, {
    ...homes(home),
    [`POST ${at("/occupancies/occ/occupants")}`]: () =>
      problem(422, "request.invalid", [{ field: "body.phone", code: "phone_invalid", message: "x" }]),
  });
  await user.click(await screen.findByRole("button", { name: m.home.addPerson }));
  const sheet = await openSheet();
  await user.type(sheet.getByLabelText(m.home.name), "Chitra Rao");
  await user.type(sheet.getByLabelText(m.home.phone), "12");
  await user.click(sheet.getByRole("radio", { name: m.relationship.parent }));
  await user.click(sheet.getByRole("button", { name: m.common.add }));
  expect(await sheet.findByText(m.fields.phone_invalid!)).toBeTruthy();
  expect(sent(`POST ${at("/occupancies/occ/occupants")}`)).toEqual([
    { display_name: "Chitra Rao", phone: "12", relationship: "parent" },
  ]);
});

test("a permission is given to somebody in the home", async () => {
  const { sent, user } = open(<Homes />, {
    ...homes(home),
    [`POST ${at("/occupancies/occ/delegations")}`]: () => [201, household],
  });
  await user.click(await screen.findByRole("button", { name: m.home.trustAdd }));
  const sheet = await openSheet();
  // Nobody gives a permission to themselves.
  expect(sheet.queryByRole("radio", { name: "Asha Rao" })).toBeNull();
  await user.click(sheet.getByRole("radio", { name: m.power.manage_vehicles }));
  await user.click(sheet.getByRole("button", { name: m.common.save }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(sent(`POST ${at("/occupancies/occ/delegations")}`)).toEqual([
    { party_id: "bimal", power: "manage_vehicles" },
  ]);
});

const application = {
  id: "app", unit_id: "u2", unit_label: "B-104", tenant: "Lata Mohan", status: "submitted", starts_on: "2027-01-01",
  ends_on: "2027-11-30", updated_at: "2026-12-29T10:00:00Z", version: 1, kind: "let", agreement: null, children_count: 0,
  people: [{ name: "Lata Mohan", relationship: "other", contact_hints: ["ending in 3333"] }], confirmed_at: null,
  confirmation_document: null, moved_in_on: null, checks: [],
  steps: [{ status: "submitted", reason: null, at: "2026-12-29T10:00:00Z" }],
};

test("an owner proposes a tenant with dates as they are written in India", async () => {
  const { sent, user } = open(<NewTenant unitId="u2" />, {
    [`POST ${at("/units/u2/tenant-applications")}`]: () => [201, application],
  });
  const from = await screen.findByLabelText(m.letting.from);
  await user.clear(from);
  await user.type(from, "01012027");
  expect((from as HTMLInputElement).value).toBe("01/01/2027");
  await user.type(screen.getByLabelText(m.letting.to), "30/11/2027");
  await user.type(screen.getByLabelText(m.home.name), "Lata Mohan");
  await user.type(screen.getByLabelText(m.home.phone), "9000033333");
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.letting.send }));
  await waitFor(() => expect(went).toHaveLength(1));
  expect(went[0]).toMatchObject({ params: { applicationId: "app" } });
  expect(sent(`POST ${at("/units/u2/tenant-applications")}`)).toMatchObject([
    {
      starts_on: "2027-01-01",
      ends_on: "2027-11-30",
      hand_in: true,
      people: [{ name: "Lata Mohan", phone: "9000033333", email: null }],
    },
  ]);
});

test("only an owner with that right is asked to agree to a tenant", async () => {
  const routes = { [`GET ${at("/tenant-applications/app")}`]: (): Answer => [200, application] };
  const { user, sent } = open(<OneApplication applicationId="app" />, {
    ...routes,
    ...homes(owned),
    [`POST ${at("/tenant-applications/app/confirm")}`]: () => problem(409, "residency.owner_changed"),
  });
  await user.click(await screen.findByRole("button", { name: m.letting.confirm }));
  expect(await screen.findByText(m.errors["residency.owner_changed"]!)).toBeTruthy();
  expect(sent(`POST ${at("/tenant-applications/app/confirm")}`)).toEqual([{}]);
});

test("without the right there is nothing to press but the way back", async () => {
  open(<OneApplication applicationId="app" />, {
    [`GET ${at("/tenant-applications/app")}`]: () => [200, application],
    ...homes({ ...owned, may_as_owner: [] }),
  });
  await screen.findByText(m.letting.next.submitted);
  expect(screen.getAllByRole("button").map((button) => button.getAttribute("aria-label"))).toEqual([m.common.back]);
});

test("a number is private until its owner shares it", async () => {
  const contact = { id: "c1", kind: "phone", hint: "ending in 2345", value: "+919820012345", visibility: "private" };
  const { sent, user } = open(<Me />, {
    [`GET ${at("/my-record")}`]: () => [200, { party: { id: "p", kind: "person", display_name: "Asha Rao" }, contacts: [contact] }],
    [`PUT ${at("/my-contact-points/c1")}`]: () => [200, { ...contact, visibility: "committee" }],
  });
  const share = await screen.findByRole("switch", { name: m.me.share("+919820012345") });
  expect((share as HTMLInputElement).checked).toBe(false);
  await noFaults();
  await user.click(share);
  await waitFor(() => expect(sent(`PUT ${at("/my-contact-points/c1")}`)).toEqual([{ visibility: "committee" }]));
});

test("everybody sees who is in the committee", async () => {
  const holder = { office: "secretary", kind: "elected", display_name: "Bimal Rao", since: "2026-04-01", until: null };
  open(<Society />, {
    [`GET ${at("/committee")}`]: () => [200, { in_office_since: "2026-04-01", planned_end: null, holders: [holder] }],
  });
  expect(await screen.findByText("Bimal Rao")).toBeTruthy();
  expect(screen.getByRole("heading", { name: m.office.secretary })).toBeTruthy();
  await noFaults();
});

test("a release refuses an address without encryption", () => {
  expect(apiAddress("https://api.example/", false)).toBe("https://api.example");
  expect(apiAddress("http://192.0.2.1:8000", true)).toBe("http://192.0.2.1:8000");
  // In a browser it falls back to its own origin, never to the plain address.
  expect(apiAddress("http://api.example", false)).toBe(location.origin);
});
