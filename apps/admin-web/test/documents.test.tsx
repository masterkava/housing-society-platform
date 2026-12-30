import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { m } from "../src/i18n";
import { at, GREEN, noFaults, open, problem } from "./harness";

const READ = ["documents.document.read"];
const ALL = [...READ, "documents.document.manage", "documents.flat.read"];

const summary = {
  id: "d1", title: "Bye-laws", category: "bye_laws", audience: "everyone", dated_on: "2026-09-27", note: null,
  unit_id: null, unit_label: null, file_name: "bye-laws.pdf", content_type: "application/pdf", size: 1_240_000,
  number: 2, added_at: "2026-09-28T10:00:00Z", restricted: false, withdrawn_at: null,
}; // prettier-ignore
const one = (number: number) => ({
  number, file_name: `v${number}.pdf`, content_type: "application/pdf", size: 1_240_000, change: null,
  added_at: "2026-09-28T10:00:00Z", added_by: "Asha",
}); // prettier-ignore
const detail = { ...summary, version: 3, withdrawn_reason: null, versions: [one(2), one(1)] };
const list = (items: unknown[]) => () => [200, { items, next_cursor: null }] as [number, unknown];
const file = (name: string) => new File(["%PDF-"], name, { type: "" });
const upload = {
  [`POST ${at("/files")}`]: () =>
    [201, { file_id: "f1", url: "https://files.example/up", method: "PUT", headers: { "Content-Type": "application/pdf" }, expires_at: "x" }] as [number, unknown],
  [`POST ${at("/files/f1/check")}`]: () => [200, {}] as [number, unknown],
};

afterEach(() => vi.unstubAllGlobals());

test("a document is sent to the storage without the access token, and then named", async () => {
  const store = vi.fn(async (_url: string, _init: RequestInit) => new Response(null));
  vi.stubGlobal("fetch", store);
  const { calls, user } = open(
    `/s/${GREEN}/documents`,
    {
      [`GET ${at("/documents")}`]: list([summary]),
      ...upload,
      [`POST ${at("/documents")}`]: () => [201, detail],
      [`GET ${at("/documents/d1")}`]: () => [200, detail],
    },
    ALL,
  );
  expect(await screen.findByText("Bye-laws · 27 Sept 2026 · PDF, 1.2 MB")).toBeTruthy();
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.documents.add }));
  await user.upload(screen.getByLabelText(m.documents.file), file("Lift_repair.PDF"));
  // The name of the file is offered as the title.
  expect(screen.getByLabelText<HTMLInputElement>(m.documents.name).value).toBe("Lift repair");
  await user.selectOptions(screen.getByLabelText(m.documents.readers), "owners");
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.common.add }));
  await screen.findByRole("heading", { name: "Bye-laws", level: 1 });
  expect(calls.find((call) => call.route === `POST ${at("/files")}`)?.body).toEqual({
    file_name: "Lift_repair.PDF",
    content_type: "application/pdf",
    size: 5,
  });
  const [url, init] = store.mock.calls[0]!;
  expect([url, init.method, init.headers, init.credentials]).toEqual([
    "https://files.example/up",
    "PUT",
    { "Content-Type": "application/pdf" },
    "omit",
  ]);
  expect(calls.find((call) => call.route === `POST ${at("/documents")}`)?.body).toEqual({
    title: "Lift repair",
    category: "circular",
    audience: "owners",
    dated_on: null,
    note: null,
    file_id: "f1",
    unit_id: null,
  });
});

test("a file that is refused is explained beside it, and nothing is added", async () => {
  vi.stubGlobal("fetch", async () => new Response(null));
  const { user } = open(
    `/s/${GREEN}/documents`,
    {
      [`GET ${at("/documents")}`]: list([]),
      ...upload,
      [`POST ${at("/files/f1/check")}`]: () =>
        problem(422, "request.invalid", [{ field: "body.file", code: "file_infected", message: "x" }]),
    },
    ALL,
  );
  await screen.findByText(m.documents.empty);
  await user.click(screen.getByRole("button", { name: m.documents.add }));
  await user.upload(screen.getByLabelText(m.documents.file), file("a.pdf"));
  await user.type(screen.getByLabelText(m.documents.name), "lpha");
  await user.click(screen.getByRole("button", { name: m.common.add }));
  expect(await screen.findByText(m.fields.file_infected!)).toBeTruthy();
});

test("an earlier version opens by its number, and withdrawing needs a reason", async () => {
  const tab = { opener: {}, location: { replace: vi.fn() }, close: vi.fn() };
  vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
  let row: unknown = detail;
  const { calls, user } = open(
    `/s/${GREEN}/documents/d1`,
    {
      [`GET ${at("/documents/d1")}`]: () => [200, row],
      [`POST ${at("/documents/d1/link")}`]: () => [200, { url: "https://files.example/1", expires_at: "x" }],
      [`POST ${at("/documents/d1/withdraw")}`]: () => {
        row = { ...detail, withdrawn_at: "2026-12-30T10:00:00Z", withdrawn_reason: "Wrong file" };
        return [200, row];
      },
    },
    ALL,
  );
  await user.click(await screen.findByRole("button", { name: m.documents.open(m.documents.version(1)) }));
  await waitFor(() => expect(tab.location.replace).toHaveBeenCalledWith("https://files.example/1"));
  expect(tab.opener).toBeNull();
  expect(calls.at(-1)?.body).toEqual({ number: 1 });
  await noFaults();
  await user.click(screen.getByRole("button", { name: m.documents.withdraw }));
  const dialog = within(screen.getByRole("dialog"));
  await user.type(dialog.getByLabelText(m.common.reason), "Wrong file");
  await user.click(dialog.getByRole("button", { name: m.documents.withdraw }));
  expect(await screen.findByText("Wrong file")).toBeTruthy();
  expect(screen.queryByRole("button", { name: m.documents.withdraw })).toBeNull();
});

test("a restricted paper is fetched by the app itself, and whoever only reads gets no buttons", async () => {
  const tab = { opener: {}, location: { replace: vi.fn() }, close: vi.fn() };
  vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
  URL.createObjectURL = () => "blob:paper";
  const { calls, user } = open(
    `/s/${GREEN}/documents/d1`,
    {
      [`GET ${at("/documents/d1")}`]: () => [200, { ...detail, audience: "committee", restricted: true }],
      [`GET ${at("/documents/d1/content")}`]: () => [200, "bytes"],
    },
    READ,
  );
  await user.click(await screen.findByRole("button", { name: m.documents.openIt }));
  await waitFor(() => expect(tab.location.replace).toHaveBeenCalledWith("blob:paper"));
  expect(calls.at(-1)?.request.headers.get("Authorization")).toBe("Bearer the-token");
  expect(screen.queryByRole("button", { name: m.documents.change })).toBeNull();
  expect(screen.getByText(m.documents.onlyInside)).toBeTruthy();
});
