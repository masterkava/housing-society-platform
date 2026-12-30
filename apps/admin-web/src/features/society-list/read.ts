import type { Schemas } from "@hsp/api-client";

import type { CellTable } from "../cells";
import { type AreaKind, areaKindOf, type Column, inMetres, meaningsOf } from "./columns";

type Row = Schemas["ImportRow"];
type Values = Partial<Record<keyof Row, unknown>>;

/** How one table of a file is to be understood. People can change all of it. */
export interface Plan {
  /** Where the titles stand, counted from 0. */
  head: number;
  meanings: (Column | null)[];
  areaKind: AreaKind | null;
  metres: boolean;
  /** "101" in wing A becomes "A-101". */
  withWing: boolean;
  /** "Asha & Bimal" are two owners. */
  splitNames: boolean;
  /** Where the list says nothing about who lives in a flat. */
  ownerLivesThere: boolean;
}

export interface Line {
  /** Names a person of the list even after the plan has changed. */
  id: string;
  /** The line in the spreadsheet. */
  number: number;
  row: Row;
}

export interface Reading {
  lines: Line[];
  /** What the plan decided, so that the page can ask about it. */
  facts: {
    /** An example of a number with and without the wing. */
    wing: [string, string] | null;
    joined: string[];
    unsaid: number;
    letWithoutTenant: string[];
    secondNumbers: number[];
    minus: number;
    /** Certificates whose number of shares the list does not say. */
    withoutShares: number;
  };
  /** Lines that name no flat, such as totals. */
  skipped: number[];
}

const NEEDED = ["flat", "name"] as const;
export const missingIn = (plan: Plan) => NEEDED.filter((column) => !plan.meanings.includes(column));

const LOOK_AT = 30;

/** The row that looks most like titles. */
function findHead(rows: string[][]): number {
  let best = 0;
  let most = 0;
  rows.slice(0, LOOK_AT).forEach((row, place) => {
    const meanings = meaningsOf(row);
    const score = meanings.filter(Boolean).length + NEEDED.filter((column) => meanings.includes(column)).length * 2;
    if (score > most) [best, most] = [place, score];
  });
  return most > 0 ? best : Math.max(0, rows.findIndex((row) => row.filter(Boolean).length > 1));
}

/** The sheet of a workbook that has the flats. */
export function likelyTable(tables: CellTable[]): number {
  const known = tables.map(({ rows }) => {
    const plan = planFor(rows);
    return plan.meanings.filter(Boolean).length - missingIn(plan).length * 10;
  });
  return known.indexOf(Math.max(...known));
}

export function planFor(rows: string[][], head = findHead(rows)): Plan {
  const titles = rows[head] ?? [];
  const width = Math.max(0, ...rows.slice(head).map((row) => row.length));
  const meanings = meaningsOf(Array.from({ length: width }, (_, place) => titles[place] ?? ""));
  const area = titles[meanings.indexOf("area")] ?? "";
  return {
    head,
    meanings,
    areaKind: areaKindOf(area),
    metres: inMetres(area),
    withWing: true,
    splitNames: true,
    ownerLivesThere: true,
  };
}

const TOTAL = /^(grand |sub ?)?totals?\b/i;
const WING = /\b(wing|building|bldg|tower|block)\b/i;

/** Turns the table into what the server takes: one row for each person in each flat. The server checks
 * every value, so what cannot be understood is sent as it stands. */
export function readList({ name: sheetName, rows }: CellTable, plan: Plan): Reading {
  const facts: Reading["facts"] = {
    wing: null, joined: [], unsaid: 0, letWithoutTenant: [], secondNumbers: [], minus: 0, withoutShares: 0,
  }; // prettier-ignore
  const skipped: number[] = [];
  const has = (column: Column) => plan.meanings.includes(column);
  const personPerLine = has("part");
  let building = !has("building") && WING.test(sheetName) ? sheetName : "";
  let lastFlat = "";
  const found: { number: number; cell: (column: Column) => string; flat: string; building: string }[] = [];
  rows.slice(plan.head + 1).forEach((cells, place) => {
    const number = plan.head + place + 2;
    const filled = cells.filter(Boolean);
    if (filled.length === 0) return;
    const cell = (column: Column) => oneLine(cells[plan.meanings.indexOf(column)] ?? "");
    if (!has("building") && filled.length === 1 && WING.test(filled[0]!)) {
      building = oneLine(filled[0]!);
      return;
    }
    const flat = cell("flat");
    const named = cell("name") || cell("tenant_name");
    if (cells.some((one) => TOTAL.test(one)) || (!named && !/\d/.test(flat))) {
      skipped.push(number);
      return;
    }
    // Merged cells keep their text in the first line only.
    building = cell("building") || building;
    lastFlat = flat || lastFlat;
    found.push({ number, cell, flat: lastFlat, building });
  });

  const label = wingLabels(found, facts);
  const lines: Line[] = [];
  const byFlat = new Map<string, Line[]>();
  for (const { number, cell, flat, building } of found) {
    const full = plan.withWing ? label(flat, building) : flat;
    const ofFlat: Values = { flat: full, building, floor: cell("floor"), kind: asKind(cell("kind")) };
    const figures: Values = { area: asArea(cell("area"), plan.metres), ...duesOf(cell, facts) };
    let count = 0;
    const add = (values: Values) => {
      const row = Object.fromEntries(
        Object.entries({ ...ofFlat, ...values }).filter(([, value]) => value !== "" && value !== undefined),
      ) as unknown as Row;
      const line = { id: `${number}.${count++}`, number, row };
      lines.push(line);
      byFlat.set(full.toLowerCase(), [...(byFlat.get(full.toLowerCase()) ?? []), line]);
    };
    const first = (text: string) => {
      const parts = severalIn(text);
      if (parts.length > 1 && facts.secondNumbers.at(-1) !== number) facts.secondNumbers.push(number);
      return parts[0] ?? "";
    };
    const lives = livesThere(cell("lives_here"));
    const shares = asCount(cell("certificate_shares"));
    if (cell("certificate_number") && !shares) facts.withoutShares++;
    const person: Values = {
      phone: first(cell("phone")),
      email: first(cell("email")),
      since: asDay(cell("since")),
      share: asShare(cell("share")),
      relationship: asWord(cell("relationship")),
      member_class: asWord(cell("member_class")),
      register_number: cell("register_number"),
      holder_order: asCount(cell("holder_order")),
      certificate_number: shares && cell("certificate_number"),
      certificate_shares: shares,
      lives_here: lives === "let" ? false : lives,
    };
    const part = personPerLine ? asPart(cell("part")) : "owner";
    const owns = part === "owner";
    const names = owns ? peopleIn(cell("name")) : [cell("name")];
    if (names.length > 1) facts.joined.push(cell("name"));
    const owners = plan.splitNames ? names : [cell("name")];
    add({ ...figures, ...person, part, name: owners[0] ?? "" });
    const more = [...owners.slice(1), ...(plan.splitNames ? peopleIn(cell("co_owner")) : [cell("co_owner")])];
    for (const name of more.filter(Boolean)) add({ part: "owner", name, since: person.since });
    if (cell("tenant_name"))
      add({
        part: "tenant",
        name: cell("tenant_name"),
        phone: first(cell("tenant_phone")),
        email: first(cell("tenant_email")),
        since: asDay(cell("tenant_since")),
      });
    else if (lives === "let" && !personPerLine) facts.letWithoutTenant.push(full);
  }
  for (const flat of byFlat.values()) {
    const owners = flat.filter(({ row }) => row.part === "owner");
    if (owners.length === 0 || flat.some(({ row }) => row.part === "tenant")) continue;
    if (owners.some(({ row }) => row.lives_here !== undefined)) continue;
    facts.unsaid++;
    if (plan.ownerLivesThere) owners[0]!.row.lives_here = true;
  }
  return { lines, facts, skipped };
}

/** Numbers often repeat in every wing. In the society a number belongs to one flat only. */
function wingLabels(found: { flat: string; building: string }[], facts: Reading["facts"]) {
  const wingsOf = new Map<string, Set<string>>();
  for (const { flat, building } of found) wingsOf.set(flat, (wingsOf.get(flat) ?? new Set()).add(building));
  const repeated = [...wingsOf.values()].some((wings) => wings.size > 1);
  const add = (flat: string, building: string) => {
    const code = building.replace(/\b(wing|building|bldg|tower|block|no)\b\.?/gi, "").trim() || building;
    if (!code || (code.length > 4 && !repeated)) return flat;
    return flat.toLowerCase().startsWith(code.toLowerCase()) ? flat : `${code}-${flat}`;
  };
  const changed = found.find(({ flat, building }) => add(flat, building) !== flat);
  if (changed) facts.wing = [add(changed.flat, changed.building), changed.flat];
  return add;
}

const oneLine = (cell: string) => cell.replace(/\s*\n\s*/g, "\n").replace(/[^\S\n]+/g, " ").trim();

// "Shah & Sons" is one owner.
const COMPANY = /\b(sons|co|company|ltd|limited|pvt|llp|bros|brothers|associates|traders|enterprises?|trust|bank|huf|industries|stores?)\b/i;
const TITLES = /\b(mr|mrs|ms|miss|smt|shri|sri|dr|late)\b\.?/gi;

function peopleIn(cell: string): string[] {
  const whole = cell.replace(/\n/g, " ").trim();
  if (!whole) return [];
  const parts = cell.split(/\s*(?:&|\/|;|\n|\band\b)\s*/i).filter(Boolean);
  // "Mr. & Mrs. Shah" does not name two people.
  const names = parts.every((part) => part.replace(TITLES, "").replace(/[^\p{L}]/gu, "").length > 1);
  return parts.length > 1 && names && !COMPANY.test(whole) ? parts : [whole];
}

/** "9000000001 / 9000000002" holds two numbers, and "98200 12345" one. */
const severalIn = (cell: string) => {
  const parts = cell.split(/\s*[/,;\n]\s*/).filter((part) => part.length > 5);
  return parts.length ? parts : [cell];
};

type Reads = (column: Column) => string;

function duesOf(cell: Reads, facts: Reading["facts"]): Values {
  const arrears = asAmount(cell("arrears"));
  const interest = asAmount(cell("arrears_interest"));
  const advance = asAmount(cell("advance"));
  const values: Values = { arrears_since: asDay(cell("arrears_since")) };
  // In a list of balances, a minus is what the society owes the member.
  if (arrears.minus) {
    facts.minus++;
    values.advance = arrears.text;
  } else values.arrears = arrears.text;
  if (interest.text) values.arrears_interest = interest.minus ? `-${interest.text}` : interest.text;
  // Both would be a contradiction, which the person sees when the server names the amount.
  if (advance.text) values.advance = values.advance ? `${String(values.advance)} + ${advance.text}` : advance.text;
  return values;
}

/** Amounts stay text. Only signs and ornaments go. */
export function asAmount(cell: string): { text: string; minus: boolean } {
  const bare = cell.replace(/₹|\brs\b\.?|\binr\b|\/-|[\s,]/gi, "");
  if (/^(-|–|nil|na|n\/a|none)?$/i.test(bare)) return { text: "", minus: false };
  const [, open, sign, digits, after, side] = /^(\()?([-+])?(\d*\.?\d+|\d+\.)(-)?\)?(cr|dr)?\.?$/i.exec(bare) ?? [];
  if (!digits) return { text: cell, minus: false };
  const text = digits.replace(/^\./, "0.").replace(/\.$/, "");
  if (/^0+(\.0+)?$/.test(text)) return { text: "", minus: false };
  return { text, minus: Boolean(open || sign === "-" || after || side?.toLowerCase() === "cr") };
}

const SQUARE_FEET = 10.76391;

function asArea(cell: string, metres: boolean): string {
  const [, number] = /^([\d,]+(?:\.\d+)?)\s*(?:sq\.?|square)?\s*(?:f(?:ee)?t|m(?:t|tr|etre|eter)?s?)?\.?$/i.exec(cell) ?? [];
  if (!number) return cell;
  const size = Number(number.replaceAll(",", "")) * (metres ? SQUARE_FEET : 1);
  return size ? String(Number(size.toFixed(2))) : "";
}

function livesThere(cell: string): boolean | "let" | string {
  const word = cell.toLowerCase();
  if (!word) return "";
  if (/\b(tenants?|tenanted|rent(ed)?|let|leased?|licen[sc]ed?)\b/.test(word)) return "let";
  if (/^(no|n|false|0)$|\b(vacant|empty|locked|closed|unsold|not)\b/.test(word)) return false;
  return /^(yes|y|true|1)$|\b(self|owners?|occupied|residing)\b/.test(word) ? true : cell;
}

function asPart(cell: string): string {
  const word = cell.toLowerCase().trim();
  if (/^(o|owners?|co-?owner|joint owner|self|member)$/.test(word)) return "owner";
  if (/^(t|tenants?|renter|licensee|on rent|rented)$/.test(word)) return "tenant";
  return /^(f|family( member)?)$/.test(word) ? "family" : word;
}

const KINDS: [RegExp, string][] = [
  [/\brow ?house\b/, "row_house"],
  [/\b(villa|bungalow)\b/, "villa"],
  [/\b(shop|commercial)\b/, "shop"],
  [/\boffice\b/, "office"],
  [/\b(flat|apartment|resi\w*|\d* ?(bhk|rk))\b|\d(bhk|rk)\b/, "flat"],
];
const asKind = (cell: string) => KINDS.find(([rule]) => rule.test(cell.toLowerCase().replace("_", " ")))?.[1] ?? cell;

const asWord = (cell: string) => cell.toLowerCase().replace(/[\s-]+/g, "_");
const asCount = (cell: string) => (/^\d{1,9}$/.test(cell) ? Number(cell) : cell);

/** "1/2", "50%", and 0.5, which is how Excel keeps 50%. */
function asShare(cell: string): string {
  const text = cell.replace(/\s/g, "");
  const [, percent] = /^(\d{1,3})(?:\.0+)?%$/.exec(text) ?? [];
  if (percent) return `${percent}/100`;
  const [, part] = /^0\.(\d{1,2})$/.exec(text) ?? [];
  if (part) return `${Number(part.padEnd(2, "0"))}/100`;
  return text === "1" ? "1/1" : text;
}

const MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];

/** "3/12/2019" is the third of December, as everybody in India writes it. */
export function asDay(cell: string): string {
  const [, day, month, year] = /^(\d{1,2})[\s/.-]+(\d{1,2}|[a-z]{3,9})[\s/.,-]+(\d{4}|\d{2})$/i.exec(cell) ?? [];
  if (!day || !month || !year) return cell;
  const number = /\d/.test(month) ? Number(month) : MONTHS.indexOf(month.slice(0, 3).toLowerCase()) + 1;
  if (!number) return cell;
  // Nobody bought a flat in 2087.
  const full = year.length === 4 ? year : Number(year) > 50 ? `19${year}` : `20${year}`;
  return `${full}-${String(number).padStart(2, "0")}-${day.padStart(2, "0")}`;
}

/** What somebody typed in place of a value that the server refused. */
export function corrected(field: string, text: string): unknown {
  switch (field) {
    case "since":
    case "arrears_since":
      return asDay(text);
    case "part":
      return asPart(text);
    case "kind":
      return asKind(text);
    case "share":
      return asShare(text);
    case "lives_here":
      return livesThere(text);
    case "relationship":
    case "member_class":
      return asWord(text);
    case "holder_order":
    case "certificate_shares":
      return asCount(text);
    case "area":
      return asArea(text, false);
    case "arrears":
    case "arrears_interest":
    case "advance": {
      // A minus has a column of its own here, so the server refuses it.
      const { text: amount, minus } = asAmount(text);
      return minus ? `-${amount}` : amount;
    }
    default:
      return text;
  }
}
