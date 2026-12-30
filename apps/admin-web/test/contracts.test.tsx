import { screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { m } from "../src/i18n";
import { at, GREEN, type Handler, noFaults, open, problem } from "./harness";

const READ = ["assets.contract.read", "society.structure.read"];
const ALL = [...READ, "assets.contract.manage"];

const lift = {
  id: "c1", version: 1, kind: "lift", covers: "Both lifts", vendor_id: null, company_name: "Example Lifts",
  starts_on: "2026-04-01", ends_on: "2027-03-31", amount: "64000.00", note: null, state: "ending", remind_on: "2027-03-01",
  file_id: null, file_name: null, renews_id: null, renewed_by: null, closed_at: null, close_reason: null,
}; // prettier-ignore
const tank = { ...lift, id: "c2", kind: "water_tank", covers: "Both tanks", state: "running" };
const list = (items: unknown[]): Record<string, Handler> => ({
  [`GET ${at("/maintenance-contracts")}`]: () => [200, { items, next_cursor: null }],
});
const vendors: Record<string, Handler> = {
  [`GET ${at("/maintenance-contract-vendors")}`]: () => [200, { items: [{ id: "v1", name: "Bright" }] }],
};
const one = (contract: unknown): Record<string, Handler> => ({
  ...vendors,
  [`GET ${at("/maintenance-contracts/c1")}`]: () => [200, contract],
});
const here = `/s/${GREEN}/contracts`;

test("the list says where each contract stands, and past ones are apart", async () => {
  const { calls, user } = open(here, list([lift, tank]), READ);
  expect(await screen.findByText("Both lifts")).toBeTruthy();
  expect(screen.getByText(m.contracts.state.ending)).toBeTruthy();
  expect(screen.getByText(m.contracts.state.running)).toBeTruthy();
  expect(screen.queryByRole("button", { name: m.contracts.add })).toBeNull();
  await noFaults();
  await user.click(screen.getByRole("link", { name: m.contracts.show.past }));
  await waitFor(() => expect(calls.some((call) => call.request.url.includes("show=past"))).toBe(true));
});

test("the overview names only what needs attention", async () => {
  open(`/s/${GREEN}`, list([lift, tank]), [...READ, "society.profile.read"]);
  expect(await screen.findByRole("heading", { name: m.contracts.attention })).toBeTruthy();
  expect(screen.getByText("Both lifts")).toBeTruthy();
  expect(screen.queryByText("Both tanks")).toBeNull();
});

test("a new contract runs for a year unless somebody says otherwise", async () => {
  const { calls, user } = open(
    here,
    { ...list([]), ...one(lift), [`POST ${at("/maintenance-contracts")}`]: () => [201, lift] },
    ALL,
  );
  await screen.findByText(m.contracts.none);
  await user.click(screen.getByRole("button", { name: m.contracts.add }));
  const dialog = within(await screen.findByRole("dialog"));
  await user.type(dialog.getByLabelText(m.contracts.covers), "Both lifts");
  await user.type(dialog.getByLabelText(m.contracts.companyName), "Example Lifts");
  await user.type(dialog.getByLabelText(m.contracts.from), "2026-04-01");
  expect(dialog.getByLabelText<HTMLInputElement>(m.contracts.to).value).toBe("2027-03-31");
  await noFaults();
  await user.click(dialog.getByRole("button", { name: m.common.save }));
  expect(await screen.findByText(m.contracts.ending("31 Mar 2027"))).toBeTruthy();
  const sent = calls.find((call) => call.route === `POST ${at("/maintenance-contracts")}`)!;
  expect(sent.body).toEqual({
    kind: "lift", covers: "Both lifts", vendor_id: null, company: "Example Lifts", starts_on: "2026-04-01",
    ends_on: "2027-03-31", amount: null, note: null, file_id: null,
  }); // prettier-ignore
  expect(sent.request.headers.get("idempotency-key")).toBeTruthy();
});

test("a renewal begins the day after, and may go to a vendor of the society", async () => {
  const { calls, user } = open(
    `${here}/c1`,
    { ...one(lift), [`POST ${at("/maintenance-contracts/c1/renew")}`]: () => [201, lift] },
    ALL,
  );
  await user.click(await screen.findByRole("button", { name: m.contracts.renew }));
  const dialog = within(await screen.findByRole("dialog"));
  await user.selectOptions(dialog.getByLabelText(m.contracts.vendor), "v1");
  await user.type(dialog.getByLabelText(m.contracts.amount), "70,000");
  await noFaults();
  await user.click(dialog.getByRole("button", { name: m.contracts.renew }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(calls.find((call) => call.route.endsWith("/renew"))!.body).toMatchObject({
    vendor_id: "v1", company: null, starts_on: "2027-04-01", ends_on: "2028-03-31", amount: "70000",
  }); // prettier-ignore
});

test("closing needs a reason, and a refusal is explained", async () => {
  const { user } = open(
    `${here}/c1`,
    { ...one(lift), [`POST ${at("/maintenance-contracts/c1/close")}`]: () => problem(409, "assets.already_renewed") },
    ALL,
  );
  await user.click(await screen.findByRole("button", { name: m.contracts.close }));
  const dialog = within(screen.getByRole("dialog"));
  await user.type(dialog.getByLabelText(m.common.reason), "Lift is replaced");
  await user.click(dialog.getByRole("button", { name: m.contracts.close }));
  expect(await dialog.findByText(m.errors["assets.already_renewed"]!)).toBeTruthy();
});
