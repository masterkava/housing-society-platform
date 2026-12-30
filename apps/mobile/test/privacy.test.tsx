import { screen, waitFor } from "@testing-library/react";
import { expect, test } from "vitest";

import { Homes } from "../src/features/home";
import { Me } from "../src/features/me";
import { Privacy } from "../src/features/privacy";
import { m } from "../src/i18n";
import { changeView } from "../src/services/view";
import { at, noFaults, open, problem } from "./harness";
import { went } from "./setup";

const NOTICE = `GET ${at("/privacy-notice")}`;
const SEEN = `POST ${at("/privacy-notice/seen")}`;
const fresh = { version: 1, seen_at: null, deleted_after: [] };
const read = { ...fresh, seen_at: "2027-01-15T10:00:00Z" };
const NO_HOMES = { [`GET ${at("/homes")}`]: () => [200, { items: [] }] as [number, unknown] };

test("the first screen asks to read the notice until it was read", async () => {
  const { user, close } = open(<Homes />, { ...NO_HOMES, [NOTICE]: () => [200, fresh] });
  await user.click(await screen.findByRole("button", { name: m.privacy.read }));
  expect(went.at(-1)).toMatchObject({ pathname: "/s/[societyId]/privacy" });
  close();
  open(<Homes />, { ...NO_HOMES, [NOTICE]: () => [200, read] });
  await screen.findByText(m.home.none);
  expect(screen.queryByText(m.privacy.news)).toBeNull();
});

test("reading is confirmed for the version that was shown, and is no consent", async () => {
  let now = fresh as typeof fresh | typeof read;
  const { sent, user } = open(<Privacy />, {
    [NOTICE]: () => [200, now],
    [SEEN]: () => {
      now = read;
      return [204, null];
    },
  });
  await user.click(await screen.findByRole("button", { name: m.privacy.done }));
  expect(await screen.findByText(/^You read this on 15 Jan 2027/)).toBeTruthy();
  expect(sent(SEEN)).toEqual([{ version: 1 }]);
  expect(screen.queryByRole("button", { name: m.privacy.done })).toBeNull();
  await noFaults();
});

test("it says how long things stay, as the society has decided", async () => {
  const { close } = open(<Privacy />, { [NOTICE]: () => [200, read] });
  expect(await screen.findByText(m.privacy.notYet)).toBeTruthy();
  close();
  open(<Privacy />, { [NOTICE]: () => [200, { ...read, deleted_after: [{ kind: "visitors", days: 365 }] }] });
  expect(await screen.findByText(m.oldKind.visitors)).toBeTruthy();
  expect(screen.getByText(m.privacy.after(365))).toBeTruthy();
  expect(screen.queryByText(m.privacy.notYet)).toBeNull();
});

test("a text that changed meanwhile has to be read again", async () => {
  const { user } = open(<Privacy />, { [NOTICE]: () => [200, fresh], [SEEN]: () => problem(409, "privacy.notice_changed") });
  await user.click(await screen.findByRole("button", { name: m.privacy.done }));
  expect(await screen.findByText(m.errors["privacy.notice_changed"]!)).toBeTruthy();
});

test("it is always there under one's own page, in the language of the app", async () => {
  changeView({ language: "mr" });
  const { user } = open(<Me />, { [`GET ${at("/my-record")}`]: () => [200, { party: null, contacts: [] }] });
  await user.click(await screen.findByRole("link", { name: "तुमची वैयक्तिक माहिती" }));
  await waitFor(() => expect(went.at(-1)).toMatchObject({ pathname: "/s/[societyId]/privacy" }));
});
