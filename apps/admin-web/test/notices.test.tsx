import { screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { asInput, unfinished } from "../src/features/notices/audience";
import { m } from "../src/i18n";
import { at, GREEN, type Handler, noFaults, open, problem, TOWER } from "./harness";

const READ = ["announcements.notice.read", "society.structure.read"];
const WRITER = [...READ, "announcements.notice.manage", "announcements.notice.withdraw", "announcements.emergency.send"];
const SECRETARY = [...WRITER, "announcements.notice.publish"];

const reach = { told: 0, read: 0, alerts_sent: 0, alerts_waiting: 0, alerts_failed: 0, without_app: 0 };
const draft = {
  id: "n1", version: 3, kind: "general", status: "draft", title: "Painting begins", body: "From Monday.", urgent: false,
  groups: ["everyone"], node_ids: [] as string[], units: [] as { id: string; label: string }[], show_until: "2027-02-01",
  written_by: "Asha", written_by_me: false, updated_at: "2027-01-10T05:00:00Z", reject_reason: null as string | null,
  published_by: null as string | null, send_at: null as string | null, sent_at: null as string | null,
  withdrawn_at: null, withdraw_reason: null, meeting: null, reach,
}; // prettier-ignore
const sent = {
  ...draft, status: "sent", published_by: "Devan", sent_at: "2027-01-11T05:00:00Z",
  reach: { ...reach, told: 40, read: 12, alerts_sent: 38, alerts_failed: 2, without_app: 1 },
}; // prettier-ignore
const list = (items: unknown[], items_open: unknown[] = []): Record<string, Handler> => ({
  [`GET ${at("/notices")}`]: (request) => [
    200,
    { items: request.url.includes("show=open") ? items_open : items, next_cursor: null },
  ],
});
const one = (notice: unknown): Record<string, Handler> => ({ [`GET ${at("/notices/n1")}`]: () => [200, notice] });
const count = (with_login: number, without_login = 0): Handler => () => [200, { with_login, without_login }];
const here = `/s/${GREEN}/notices`;

test("the list shows how far each notice got, and how many wait for approval", async () => {
  const rows = [{ ...sent, groups: ["tenants", "owners"], node_ids: [TOWER] }];
  const { user } = open(here, list(rows, [{ ...draft, id: "n2", status: "submitted" }]), SECRETARY);
  expect(await screen.findByText(m.notices.readBy(12, 40))).toBeTruthy();
  expect(await screen.findByText(/Owners and tenants in Tower A/)).toBeTruthy();
  const tabs = within(screen.getByRole("navigation", { name: m.notices.title }));
  await user.click(await tabs.findByRole("link", { name: /1$/ }));
  expect(await screen.findByText(m.notices.status.submitted)).toBeTruthy();
  await noFaults();
});

test("whoever may only read sees no buttons", async () => {
  open(here, list([]), READ);
  expect(await screen.findByText(m.notices.empty)).toBeTruthy();
  expect(screen.queryByRole("link", { name: m.notices.write })).toBeNull();
  expect(screen.queryByRole("button", { name: m.notices.emergency })).toBeNull();
});

test("a draft names its audience, and the number of people follows the choice", async () => {
  const { calls, user } = open(
    `${here}/new`,
    {
      [`POST ${at("/notice-audiences")}`]: async (request) =>
        ((await request.clone().json()) as { node_ids: string[] }).node_ids.length ? count(7, 2)(request) : count(90)(request),
      [`POST ${at("/notices")}`]: () => [201, draft],
      ...one(draft),
    },
    WRITER,
  );
  expect(await screen.findByText(m.notices.reaches(90))).toBeTruthy();
  await user.selectOptions(screen.getByLabelText(m.notices.kind), "service");
  await user.type(screen.getByLabelText(m.notices.heading), "No water");
  await user.type(screen.getByLabelText(m.notices.body), "From ten.");
  await user.click(screen.getByLabelText(m.notices.urgent));
  await user.click(screen.getByRole("checkbox", { name: /^Owners/ }));
  expect((screen.getByRole("checkbox", { name: /^Everyone/ }) as HTMLInputElement).checked).toBe(false);
  await user.click(await screen.findByRole("radio", { name: m.notices.place.nodes }));
  // No building yet. That is not the same as the whole society.
  expect((screen.getByRole("button", { name: m.notices.saveDraft }) as HTMLButtonElement).disabled).toBe(true);
  await user.click(await screen.findByRole("checkbox", { name: "Tower A" }));
  expect(await screen.findByText(m.notices.reaches(7))).toBeTruthy();
  expect(screen.getByText(m.notices.noLogin(2), { exact: false })).toBeTruthy();
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.notices.saveDraft }));
  expect(await screen.findByRole("button", { name: m.notices.submit })).toBeTruthy();
  expect(calls.find((call) => call.route === `POST ${at("/notices")}`)!.body).toMatchObject({
    kind: "service", title: "No water", body: "From ten.", urgent: true,
    audience: { groups: ["owners"], node_ids: [TOWER], unit_ids: [] },
  }); // prettier-ignore
});

test("a place counts only for groups that belong to a flat", () => {
  const flats = { place: "units" as const, nodes: [], units: [{ id: "u1", label: "A-101" }] };
  expect(asInput({ groups: ["owners"], ...flats }).unit_ids).toEqual(["u1"]);
  expect(asInput({ groups: ["owners", "staff"], ...flats }).unit_ids).toEqual([]);
  expect(unfinished({ groups: ["owners"], ...flats, units: [] })).toBe(true);
  expect(unfinished({ groups: ["staff"], ...flats, units: [] })).toBe(false);
  expect(unfinished({ groups: [], ...flats })).toBe(true);
});

test("single flats are added and left out again, and a refusal is shown beside the choice", async () => {
  const { calls, user } = open(
    `${here}/n1/edit`,
    {
      ...one({ ...draft, groups: ["residents"], units: [{ id: "unit-A-201", label: "A-201" }] }),
      [`POST ${at("/notice-audiences")}`]: count(1),
      [`PUT ${at("/notices/n1")}`]: () =>
        problem(422, "request.invalid", [{ field: "body.audience", code: "unknown_place", message: "x" }]),
    },
    WRITER,
  );
  await user.type(await screen.findByLabelText(m.unitPicker.flat), "A-1");
  await user.click(await screen.findByRole("button", { name: "A-101" }));
  await user.click(screen.getByRole("button", { name: m.notices.unpick("A-201") }));
  await user.click(screen.getByRole("button", { name: m.notices.saveDraft }));
  expect(await screen.findByText(m.fields.unknown_place!)).toBeTruthy();
  expect(calls.find((call) => call.route.startsWith("PUT"))!.body).toMatchObject({
    version: 3,
    audience: { groups: ["residents"], unit_ids: ["unit-A-101"], node_ids: [] },
  });
});

test("the secretary publishes for a later time in India", async () => {
  let now: unknown = { ...draft, status: "submitted" };
  const { calls, user } = open(
    `${here}/n1`,
    {
      [`GET ${at("/notices/n1")}`]: () => [200, now],
      [`POST ${at("/notices/n1/publish")}`]: () => {
        now = { ...draft, status: "scheduled", send_at: "2099-01-20T03:30:00Z", published_by: "Devan" };
        return [200, now];
      },
    },
    SECRETARY,
  );
  await user.click(await screen.findByRole("button", { name: m.notices.publish }));
  const dialog = within(screen.getByRole("dialog"));
  await user.click(dialog.getByRole("radio", { name: m.notices.later }));
  const when = dialog.getByLabelText(m.notices.at) as HTMLInputElement;
  await user.type(when, "2099-01-20T09:00");
  await noFaults();
  await user.click(dialog.getByRole("button", { name: m.notices.publish }));
  expect(await screen.findByText(/^Goes out 20 Jan 2099/)).toBeTruthy();
  expect(calls.find((call) => call.route.endsWith("/publish"))!.body).toEqual({
    version: 3,
    send_at: "2099-01-20T09:00:00+05:30",
    accept_short_notice: false,
  });
});

test("whoever may not publish asks for approval, and reads why it came back", async () => {
  let asked = false;
  const { user } = open(
    `${here}/n1`,
    {
      [`GET ${at("/notices/n1")}`]: () => [200, { ...draft, status: asked ? "submitted" : "draft", reject_reason: "Say which wing" }],
      [`POST ${at("/notices/n1/submit")}`]: () => ((asked = true), [200, draft]),
    },
    WRITER,
  );
  expect(await screen.findByText(m.notices.returned("Say which wing"))).toBeTruthy();
  expect(screen.queryByRole("button", { name: m.notices.publish })).toBeNull();
  await user.click(screen.getByRole("button", { name: m.notices.submit }));
  expect(await screen.findByText(m.notices.submitted)).toBeTruthy();
});

test("the office sees who has not read a notice and who has to be told another way", async () => {
  const person = { id: "r1", name: "Chitra", flats: "A-101", has_login: true, read_at: null, alert: "failed" };
  const { user } = open(
    `${here}/n1`,
    {
      ...one(sent),
      [`GET ${at("/notices/n1/recipients")}`]: (request) => [
        200,
        {
          items: request.url.includes("without_app")
            ? [{ ...person, id: "r2", name: "Hari", has_login: false, alert: null }]
            : [person],
          next_cursor: null,
        },
      ],
      [`POST ${at("/notices/n1/withdraw")}`]: () => [200, sent],
    },
    SECRETARY,
  );
  const row = within((await screen.findByRole("rowheader", { name: "Chitra" })).closest("tr")!);
  expect(row.getByText(m.notices.unread)).toBeTruthy();
  expect(row.getByText(m.notices.alert.failed!)).toBeTruthy();
  await user.selectOptions(screen.getByLabelText(m.notices.recipients), "without_app");
  expect(await screen.findByText(m.notices.tell)).toBeTruthy();
  await noFaults();
  expect(screen.queryByRole("link", { name: m.common.change })).toBeNull();
  await user.click(screen.getByRole("button", { name: m.notices.withdraw }));
  expect(within(screen.getByRole("dialog")).getByText(m.notices.withdrawHelp)).toBeTruthy();
});

test("an emergency names the number of people, and asks again when that number has changed", async () => {
  let people = 40;
  let attempts = 0;
  const { calls, user } = open(
    here,
    {
      ...list([]),
      ...one({ ...sent, kind: "emergency" }),
      [`GET ${at("/notices/n1/recipients")}`]: () => [200, { items: [], next_cursor: null }],
      [`POST ${at("/notice-audiences")}`]: (request) => count(people)(request),
      [`POST ${at("/emergency-notices")}`]: () => {
        if (++attempts > 1) return [201, sent];
        people = 41;
        return problem(409, "announcements.audience_changed");
      },
    },
    WRITER,
  );
  await user.click(await screen.findByRole("button", { name: m.notices.emergency }));
  const dialog = within(screen.getByRole("dialog"));
  await user.type(dialog.getByLabelText(m.notices.heading), "Gas leak");
  await user.type(dialog.getByLabelText(m.notices.emergencyBody), "Leave by the stairs.");
  await user.click(await dialog.findByRole("button", { name: m.notices.emergencySend(40) }));
  expect(await dialog.findByText(m.errors["announcements.audience_changed"]!)).toBeTruthy();
  await noFaults();
  await user.click(await dialog.findByRole("button", { name: m.notices.emergencySend(41) }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  const tries = calls.filter((call) => call.route === `POST ${at("/emergency-notices")}`);
  expect(tries.map((call) => (call.body as { confirmed: unknown }).confirmed)).toEqual([
    { with_login: 40, without_login: 0 },
    { with_login: 41, without_login: 0 },
  ]);
});

const annual = { kind: "annual", on: "2099-02-10", days_needed: 14, send_by: "2099-01-26", days_given: 20, too_late: false };

test("whoever writes about a meeting sees by when it has to go out", async () => {
  const { calls, user } = open(
    `${here}/new`,
    {
      [`POST ${at("/notice-audiences")}`]: count(90),
      [`POST ${at("/meeting-notice-checks")}`]: async (request) => {
        const { on } = (await request.clone().json()) as { on: string };
        return [200, on === annual.on ? annual : { ...annual, on, days_given: 9, too_late: true }];
      },
      [`POST ${at("/notices")}`]: () => [201, { ...draft, kind: "meeting", meeting: annual }],
      ...one({ ...draft, kind: "meeting", meeting: annual }),
    },
    SECRETARY,
  );
  await user.selectOptions(await screen.findByLabelText(m.notices.kind), "meeting");
  const day = screen.getByLabelText(m.notices.meetingOn);
  await user.type(day, "2099-02-01");
  expect(await screen.findByText(m.notices.tooLateNow("14 clear days", "9 clear days"))).toBeTruthy();
  await user.clear(day);
  await user.type(day, "2099-02-10");
  expect(await screen.findByText(m.notices.inTime("14 clear days", "26 Jan 2099"))).toBeTruthy();
  await noFaults();
  await user.type(screen.getByLabelText(m.notices.heading), "Annual meeting");
  await user.type(screen.getByLabelText(m.notices.body), "In the hall");
  await user.click(screen.getByRole("button", { name: m.notices.saveDraft }));
  expect(await screen.findByText("Annual general meeting, 10 Feb 2099")).toBeTruthy();
  expect(calls.find((call) => call.route === `POST ${at("/notices")}`)!.body).toMatchObject({
    kind: "meeting",
    meeting: { kind: "annual", on: "2099-02-10" },
  });
});

test("a late notice of a meeting is published only by somebody who says so", async () => {
  const { calls, user } = open(
    `${here}/n1`,
    {
      ...one({ ...draft, kind: "meeting", meeting: annual }),
      [`POST ${at("/notices/n1/publish")}`]: () => [200, { ...draft, kind: "meeting", meeting: annual }],
    },
    SECRETARY,
  );
  await user.click(await screen.findByRole("button", { name: m.notices.publish }));
  const dialog = within(screen.getByRole("dialog"));
  expect(dialog.queryByLabelText(m.notices.allTheSame)).toBeNull();
  await user.click(dialog.getByRole("radio", { name: m.notices.later }));
  await user.type(dialog.getByLabelText(m.notices.at), "2099-01-27T09:00");
  expect(dialog.getByText(m.notices.tooLateThen("14 clear days", "26 Jan 2099"))).toBeTruthy();
  await noFaults();
  await user.click(dialog.getByLabelText(m.notices.allTheSame));
  await user.click(dialog.getByRole("button", { name: m.notices.publish }));
  await waitFor(() => expect(calls.find((call) => call.route.endsWith("/publish"))?.body).toMatchObject({ accept_short_notice: true }));
});
