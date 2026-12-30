import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { formatDay, spanName } from "@hsp/domain";
import { act, screen, waitFor } from "@testing-library/react";
import ts from "typescript";
import { beforeEach, expect, test } from "vitest";

import { Homes } from "../src/features/home";
import { Me } from "../src/features/me";
import { Societies } from "../src/features/societies";
import { Society } from "../src/features/society";
import { type Language, LANGUAGES, m, TEXTS } from "../src/i18n";
import { fitted, FONT } from "../src/components/text";
import { changeView, languageOfPhone, loadView } from "../src/services/view";
import { type Handler, at, noFaults, open } from "./harness";
import { went } from "./setup";

const OTHERS = ["mr", "hi"] as const;

// The catalogues

/** Every text by its place, a sentence with gaps filled by words that show where they went. */
function leaves(value: unknown, place = ""): [string, string][] {
  if (typeof value === "string") return [[place, value]];
  if (typeof value === "function") {
    const gaps = Array.from({ length: value.length }, (_, at) => `<${at}>`);
    return [[place, String((value as (...given: unknown[]) => string)(...gaps))]];
  }
  return Object.entries(value as object).flatMap(([name, inside]) => leaves(inside, `${place}/${name}`));
}

/** Refusals and mistakes that only the office can meet stay in English. */
const OFFICE = /^\/(errors|fields)\//;
const SAME = new Set(["PDF", "GST", "Word", "Excel", "DD/MM/YYYY"]);

test.each(OTHERS)("%s has every text, with the same gaps", (language) => {
  const own = new Map(leaves(TEXTS[language]));
  for (const [place, english] of leaves(TEXTS.en)) {
    const text = own.get(place);
    expect(text, place).toBeTruthy();
    const gaps = (words: string) => [...words.matchAll(/<\d>/g)].map(([gap]) => gap).sort();
    expect(gaps(text!), place).toEqual(gaps(english));
    if (OFFICE.test(place) || SAME.has(english) || !/[a-z]/i.test(english.replace(/<\d>/g, ""))) continue;
    // A pattern of brackets alone needs no words.
    if (/\p{L}/u.test(text!.replace(/<\d>/g, ""))) expect(text, place).toMatch(/[\u0900-\u097F]/);
    // No English word was left behind. These are written like this in India, too.
    const latin = text!.match(/[A-Za-z]{2,}/g) ?? [];
    expect(latin.filter((word) => !["PDF", "GST", "JPG", "PNG", "MB", "Word", "Excel"].includes(word)), place).toEqual([]);
  }
});

test.each(OTHERS)("%s explains every refusal that this app can meet", (language) => {
  const met = /^(auth|complaints|document|file|idempotency|request|residency|resource|service|visitors)\.|^(unknown|offline|privacy\.notice_changed)$/;
  for (const code of Object.keys(TEXTS.en.errors).filter((one) => met.test(one)))
    expect(TEXTS[language].errors[code], code).toMatch(/[\u0900-\u097F]/);
});

const sources = readdirSync("src", { recursive: true, encoding: "utf8" })
  .filter((name) => /\.tsx?$/.test(name))
  .map((name) => join("src", name));

test("no text is copied before the language is known", () => {
  const early: string[] = [];
  for (const file of sources) {
    const tree = ts.createSourceFile(file, readFileSync(file, "utf8"), ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
    const look = (node: ts.Node): void => {
      // What is inside a function runs later, and a type is not there at all.
      if (ts.isFunctionLike(node) || ts.isTypeNode(node)) return;
      if (ts.isPropertyAccessExpression(node) && node.expression.getText() === "m") early.push(`${file}: ${node.getText()}`);
      ts.forEachChild(node, look);
    };
    look(tree);
  }
  expect(early).toEqual([]);
});

test("every text can grow and has its font", () => {
  const own = sources.filter((file) => !file.endsWith("components/text.tsx"));
  const plain = own.filter((file) =>
    [...readFileSync(file, "utf8").matchAll(/import \{([^}]*)\} from "react-native"/g)].some(([, names]) =>
      names!.split(",").some((name) => ["Text", "TextInput"].includes(name.trim())),
    ),
  );
  expect(plain).toEqual([]);
});

// The choice

const empty: Record<string, Handler> = {
  [`GET ${at("/committee")}`]: () => [200, { holders: [], in_office_since: null, planned_end: null }],
  [`GET ${at("/my-record")}`]: () => [200, { party: null, contacts: [] }],
  [`GET ${at("/homes")}`]: () => [200, { items: [] }],
};

test("somebody who reads no English finds their language before the sign-in", async () => {
  const { user } = open(<Societies open={() => {}} />, {}, null);
  await user.type(await screen.findByLabelText(TEXTS.en.signIn.contact), "98200");
  await user.click(screen.getByRole("radio", { name: "मराठी" }));
  const field = await screen.findByLabelText(TEXTS.mr.signIn.contact);
  // What was typed is still there.
  expect((field as HTMLInputElement).value).toBe("98200");
  expect(screen.getByRole("button", { name: TEXTS.mr.signIn.send })).toBeTruthy();
  await noFaults();
});

test("the choice stays on the phone, and something unreadable does no harm", async () => {
  changeView({ language: "hi", large: true });
  await waitFor(() => expect(localStorage.getItem("hsp.view")).toBe('{"language":"hi","large":true}'));
  changeView({ language: "en", large: false });
  localStorage.setItem("hsp.view", '{"language":"hi","large":true}');
  await loadView();
  expect(m).toBe(TEXTS.hi);
  for (const text of ["not json", "null", '{"language":"toString"}']) {
    localStorage.setItem("hsp.view", text);
    await loadView();
    expect(m).toBe(TEXTS.en);
  }
});

test("before a choice the app speaks as the phone does", () => {
  expect(["mr-IN", "hi", "en-GB", "gu-IN"].map(languageOfPhone)).toEqual(["mr", "hi", "en", "en"]);
});

test("dates and months follow the language, figures stay the same", () => {
  changeView({ language: "mr" });
  expect(formatDay("2027-01-15")).toMatch(/^15 जाने/);
  expect(formatDay("2027-01-15")).toMatch(/2027/);
  changeView({ language: "hi" });
  expect(spanName("2026-10-01", 3)).toBe("अक्टूबर से दिसंबर 2026");
});

test("larger text is chosen under one's own page", async () => {
  const { user } = open(<Me />, empty);
  const help = await screen.findByText(m.view.largeHelp);
  const size = () => parseFloat(screen.getByText(m.view.largeHelp).style.fontSize);
  const before = parseFloat(help.style.fontSize);
  await user.click(screen.getByRole("switch", { name: m.view.large }));
  await waitFor(() => expect(size()).toBeGreaterThan(before * 1.2));
  await noFaults();
});

test("Devanagari gets a font that has it, and no gaps between its letters", () => {
  const title = { fontFamily: FONT.heavy, fontSize: 30, lineHeight: 34, letterSpacing: -0.4 };
  const plain = { language: "en", large: false } as const;
  expect(fitted(title, plain, "Painting")).toEqual({});
  const named = fitted(title, plain, "आशा राव");
  expect(named).toMatchObject({ fontFamily: "NotoSansDevanagari_700Bold", letterSpacing: 0 });
  expect(named.lineHeight).toBeGreaterThan(34);
  expect(fitted(title, { language: "mr", large: false }, "A-902").fontFamily).toBe("NotoSansDevanagari_700Bold");
});

// The four tabs

test("what has no tab of its own is behind the society", async () => {
  const notice = {
    id: "n1", kind: "general", title: "Painting", body: "Monday", sent_at: "2027-01-10T05:00:00Z",
    show_until: "2027-02-01", current: true, unread: true,
  }; // prettier-ignore
  const { user } = open(<Society />, { ...empty, [`GET ${at("/my-notices")}`]: () => [200, { items: [notice], next_cursor: null }] });
  await user.click(await screen.findByRole("link", { name: `${m.notices.title}, ${m.notices.count(1)}` }));
  for (const name of [m.complaints.title, m.documents.title]) await user.click(screen.getByRole("link", { name }));
  // Once in the list, and once on top of every tab.
  for (const link of screen.getAllByRole("link", { name: m.me.open })) await user.click(link);
  expect(went.map((to) => (to as { pathname: string }).pathname.split("/").at(-1))).toEqual([
    "notices", "complaints", "documents", "me", "me",
  ]); // prettier-ignore
  await noFaults();
});

test("a new bill is announced in the language of the app", async () => {
  changeView({ language: "mr" });
  const message = {
    id: "m1", category: "finance", title: "Bill for November 2026", body: "A-902. ₹3,425 to be paid by 15 Nov 2026.",
    source_type: "billing.invoice", source_id: "bill-1", created_at: "2026-11-01T04:30:00Z", read_at: null,
  }; // prettier-ignore
  const receipt = { ...message, id: "m2", title: "Receipt for ₹10", body: "x", source_type: "payments.receipt", source_id: "r1" };
  open(<Homes />, {
    ...empty,
    [`GET ${at("/my-notifications")}`]: () => [200, { items: [message, receipt], unread: 2, next_cursor: null }],
    [`GET ${at("/my-invoices/bill-1")}`]: () => [200, {
      id: "bill-1", number: "BL/1", flat: "A-902", starts_on: "2026-11-01", ends_on: "2026-11-30", due_on: "2026-11-15",
      state: "unpaid", payable: "3425.00",
    }],
    [`GET ${at("/my-receipts/r1")}`]: () => [200, { number: "RC/1", flat: "A-902", amount: "2500.00", receipt_date: "2026-11-11" }],
  }); // prettier-ignore
  expect(await screen.findByText("नोव्हेंबर 2026 चे बिल")).toBeTruthy();
  expect(screen.getByText(/^A-902\. ₹3,425, 15 नोव्हें.* पर्यंत भरा$/)).toBeTruthy();
  expect(await screen.findByText("पावती RC/1")).toBeTruthy();
  expect(screen.queryByText(/Bill|Receipt/)).toBeNull();
});

beforeEach(() => act(() => changeView({ language: "en" satisfies Language, large: false })));
test("each language is named in itself", () => expect(Object.values(LANGUAGES)).toEqual(["English", "मराठी", "हिन्दी"]));
