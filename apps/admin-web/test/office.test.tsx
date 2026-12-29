import { screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { planFlats, suggestPrefix } from "../src/features/add-flats";
import { m } from "../src/i18n";
import { at, GREEN, LAKE, noFaults, open, problem, tokens, TOWER } from "./harness";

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

test("a step that needs a second factor asks for it and then goes on", async () => {
  let confirmed = false;
  const { calls, session, user } = open("/", {
    "GET /me/societies": () => (confirmed ? [200, { items: [] }] : problem(401, "auth.step_up_needed")),
    "GET /me": () => [200, { has_authenticator: true }],
    "POST /me/step-ups": () => {
      confirmed = true;
      return [204, null];
    },
  });
  await user.type(await screen.findByLabelText(m.factor.code), "123 456");
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.factor.confirm }));
  expect(await screen.findByText(m.societies.empty)).toBeTruthy();
  expect(calls.find((call) => call.route === "POST /me/step-ups")!.body).toEqual({ code: "123456" });
  expect(session.state()).toBe("in");
});

test("somebody without an authenticator sets one up first, and sees the recovery codes once", async () => {
  let confirmed = false;
  const { user } = open("/", {
    "GET /me/societies": () => (confirmed ? [200, { items: [] }] : problem(401, "auth.step_up_needed")),
    "GET /me": () => [200, { has_authenticator: false }],
    "POST /me/authenticator": () => [200, { secret: "ABCD", uri: "otpauth://totp/x?secret=ABCD" }],
    "POST /me/authenticator/confirm": () => {
      confirmed = true;
      return [200, { recovery_codes: ["code-one"] }];
    },
  });
  expect(await screen.findByRole("img", { name: m.factor.picture })).toBeTruthy();
  await user.type(screen.getByLabelText(m.factor.code), "123456");
  await user.click(screen.getByRole("button", { name: m.factor.confirm }));
  expect(await screen.findByText("code-one")).toBeTruthy();
  await user.click(screen.getByRole("button", { name: m.factor.kept }));
  expect(await screen.findByText(m.societies.empty)).toBeTruthy();
});

test("whoever gives up the second factor is told that nothing changed", async () => {
  const { session, user } = open("/", {
    "GET /me/societies": () => problem(401, "auth.step_up_needed"),
    "GET /me": () => [200, { has_authenticator: true }],
  });
  await screen.findByLabelText(m.factor.code);
  await user.click(screen.getByRole("button", { name: m.common.cancel }));
  expect(await screen.findByText(m.errors["auth.step_up_needed"]!)).toBeTruthy();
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
