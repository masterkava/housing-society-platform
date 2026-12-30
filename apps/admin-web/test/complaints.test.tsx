import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { m } from "../src/i18n";
import { type Answer, at, GREEN, type Handler, noFaults, open, problem, TOWER } from "./harness";

const READ = ["complaints.complaint.read", "society.structure.read"];
const ALL = [...READ, "complaints.complaint.manage", "complaints.rule.manage"];

const summary = {
  id: "c1", reference: "C-2027-0007", title: "The tap drips", category: "plumbing", priority: "urgent", place: "home",
  location: "Kitchen", unit_id: "u1", unit_label: "A-101", node_id: TOWER, building: "Tower A", status: "open",
  outcome: null, assignee: null, helper: null, due_at: "2027-01-12T04:30:00Z", late: true, escalated_at: null,
  raised_at: "2027-01-10T04:30:00Z", unread: true,
}; // prettier-ignore
const line = {
  id: "e1", kind: "raised", at: "2027-01-10T04:30:00Z", by: "Farah", by_me: false, note: null, internal: false,
  assignee: null, helper: null, until: null, rating: null, photos: [],
}; // prettier-ignore
const detail = {
  ...summary, version: 1, details: "A glass in an hour", raised_by: "Farah", by_office: false, assignee_id: null,
  shared_with_owner: false, resolved_at: null, closed_at: null, rating: null,
  timeline: [{ ...line, photos: [{ id: "p1" }] }],
  may: ["comment", "note", "change", "assign", "hold", "resolve", "close"],
}; // prettier-ignore
const counts = { active: 3, waiting: 1, late: 1, on_hold: 0, to_confirm: 2, mine: 0, by_category: [] };
const one: Record<string, Handler> = {
  [`GET ${at("/complaints/c1")}`]: () => [200, detail],
  [`POST ${at("/complaints/c1/photo-links")}`]: () => [200, { items: [{ id: "p1", url: "https://files.example/p1" }] }],
};
const page = (items: unknown[] = [summary]): Record<string, Handler> => ({
  [`GET ${at("/complaints")}`]: () => [200, { items, next_cursor: null }],
  [`GET ${at("/complaint-counts")}`]: () => [200, counts],
});

afterEach(() => vi.unstubAllGlobals());

test("the list shows what is late, and a view asks the server for its own part", async () => {
  const { calls, user } = open(`/s/${GREEN}/complaints`, page(), READ);
  expect(await screen.findByText("The tap drips")).toBeTruthy();
  expect(screen.getByText(m.complaintLate, { selector: ".badge" })).toBeTruthy();
  expect(screen.getByText(/C-2027-0007 · Plumbing · A-101, Kitchen/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: m.complaints.add })).toBeNull();
  await noFaults();
  await user.click(screen.getByRole("link", { name: /^Late/ }));
  await user.type(screen.getByLabelText(m.complaints.search), "tap");
  await waitFor(() => {
    const asked = new URL(calls.filter((call) => call.route === `GET ${at("/complaints")}`).at(-1)!.request.url);
    expect(Object.fromEntries(asked.searchParams)).toEqual({ late: "true", q: "tap" });
  });
  expect(screen.getByRole("link", { name: /^Late/ }).getAttribute("aria-current")).toBe("page");
});

test("somebody of one building finds the page, and nobody else does", async () => {
  const building: Record<string, Handler> = {
    ...page(),
    [`GET ${at("/capabilities")}`]: () => [
      200,
      { society_status: "active", permissions: [], in_buildings: ["complaints.complaint.read"] },
    ],
  };
  const { user } = open(`/s/${GREEN}`, building);
  await user.click(await screen.findByRole("link", { name: m.nav.complaints }));
  expect(await screen.findByText("The tap drips")).toBeTruthy();
});

test("the office gives it to somebody, with the plumber who comes", async () => {
  let now: object = detail;
  const { calls, user } = open(
    `/s/${GREEN}/complaints/c1`,
    {
      ...one,
      [`GET ${at("/complaints/c1")}`]: () => [200, now],
      [`GET ${at("/complaint-assignees")}`]: () => [200, { items: [{ user_id: "g", name: "Ganesh" }] }],
      [`POST ${at("/complaints/c1/assign")}`]: () => {
        now = {
          ...detail, status: "assigned", assignee_id: "g", assignee: "Ganesh", helper: "Raju", may: ["start"],
          timeline: [line, { ...line, id: "e2", kind: "assigned", by: "Asha", assignee: "Ganesh", helper: "Raju" }],
        }; // prettier-ignore
        return [200, now];
      },
    },
    ALL,
  );
  const photo = await screen.findByAltText(m.complaints.photo(1, 1));
  expect(photo.getAttribute("src")).toBe("https://files.example/p1");
  expect(screen.queryByRole("button", { name: m.complaints.steps.reopen })).toBeNull();
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.complaints.steps.assign }));
  const dialog = within(screen.getByRole("dialog"));
  await user.type(dialog.getByLabelText(m.complaints.helper), "Raju");
  await dialog.findByRole("option", { name: "Ganesh" });
  await noFaults();
  await user.click(dialog.getByRole("button", { name: m.common.save }));
  expect(await screen.findByText("Given to Raju, Ganesh")).toBeTruthy();
  expect(calls.find((call) => call.route.endsWith("/assign"))?.body).toEqual({
    assignee_id: "g",
    helper: "Raju",
    note: null,
  });
  expect(screen.getByRole("button", { name: m.complaints.steps.start }).className).toContain("main");
});

test("a note for the office does not go to the resident", async () => {
  const saved = (): Answer => [201, detail];
  const { calls, user } = open(
    `/s/${GREEN}/complaints/c1`,
    { ...one, [`POST ${at("/complaints/c1/notes")}`]: saved, [`POST ${at("/complaints/c1/comments")}`]: saved },
    ALL,
  );
  const text = () => screen.getByLabelText<HTMLTextAreaElement>(m.complaints.write);
  await screen.findByLabelText(m.complaints.write);
  await user.type(text(), "Third time");
  await user.click(screen.getByLabelText(m.complaints.onlyOffice));
  await user.click(screen.getByRole("button", { name: m.complaints.send }));
  await waitFor(() => expect(text().value).toBe(""));
  await user.type(text(), "Tomorrow at ten");
  await user.click(screen.getByRole("button", { name: m.complaints.send }));
  await waitFor(() => expect(text().value).toBe(""));
  const sent = calls.filter((call) => /(notes|comments)$/.test(call.route)).map(({ route, body }) => [route, body]);
  expect(sent).toEqual([
    [`POST ${at("/complaints/c1/notes")}`, { text: "Third time", photos: [] }],
    [`POST ${at("/complaints/c1/comments")}`, { text: "Tomorrow at ten", photos: [] }],
  ]);
});

test("a complaint that is sent again names the photo that was sent before", async () => {
  vi.stubGlobal("fetch", async () => new Response(null));
  let tries = 0;
  const { calls, user } = open(
    `/s/${GREEN}/complaints`,
    {
      ...page([]),
      ...one,
      [`POST ${at("/files")}`]: () => [201, { file_id: "f1", url: "https://files.example/up", method: "PUT", headers: {}, expires_at: "x" }],
      [`POST ${at("/files/f1/check")}`]: () => [200, {}],
      [`POST ${at("/complaints")}`]: () =>
        tries++ ? [201, detail] : problem(422, "request.invalid", [{ field: "body.unit_id", code: "flat_needed", message: "" }]),
    },
    ALL,
  );
  await user.click(await screen.findByRole("button", { name: m.complaints.add }));
  await user.type(screen.getByLabelText(m.complaints.what), "The tap drips");
  await user.upload(screen.getByLabelText(m.complaints.photos), new File(["x"], "tap.png", { type: "image/png" }));
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.common.save }));
  expect(await screen.findByText(m.fields.flat_needed!)).toBeTruthy();
  await user.selectOptions(screen.getByLabelText(m.complaints.place), "building");
  await user.selectOptions(screen.getByLabelText(m.complaints.building), TOWER);
  await user.click(screen.getByRole("button", { name: m.common.save }));
  expect(await screen.findByRole("heading", { name: "The tap drips", level: 1 })).toBeTruthy();
  const made = calls.filter((call) => call.route === `POST ${at("/complaints")}`);
  expect(made[1]!.body).toMatchObject({ place: "building", node_id: TOWER, unit_id: null, photos: ["f1"] });
  expect(new Set(made.map((call) => call.request.headers.get("Idempotency-Key"))).size).toBe(1);
  expect(calls.filter((call) => call.route === `POST ${at("/files")}`)).toHaveLength(1);
});

test("the times are shown in days and changed in hours", async () => {
  const rule = { category: "plumbing", normal_hours: 48, urgent_hours: 12, assignee_id: null, assignee: null, assignee_left: false, version: null };
  const { calls, user } = open(
    `/s/${GREEN}/complaints/rules`,
    {
      [`GET ${at("/complaint-rules")}`]: () => [200, { items: [rule] }],
      [`GET ${at("/complaint-assignees")}`]: () => [200, { items: [{ user_id: "g", name: "Ganesh" }] }],
      [`PUT ${at("/complaint-rules")}`]: () => [200, { items: [rule] }],
    },
    ALL,
  );
  expect(await screen.findByText("2 days")).toBeTruthy();
  await noFaults();
  await user.click(screen.getByRole("button", { name: /Plumbing/ }));
  const hours = await screen.findByLabelText(m.complaints.normalHours);
  await user.clear(hours);
  await user.type(hours, "24");
  await user.selectOptions(screen.getByLabelText(m.complaints.goesTo), "g");
  await user.click(screen.getByRole("button", { name: m.common.save }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(calls.find((call) => call.route.startsWith("PUT"))?.body).toEqual({
    category: "plumbing",
    version: null,
    normal_hours: 24,
    urgent_hours: 12,
    assignee_id: "g",
  });
});
