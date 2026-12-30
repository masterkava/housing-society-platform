import { parseCsv } from "./csv";

export type Broken = "old_excel" | "pdf" | "unreadable" | "too_long";
export class BrokenFile extends Error {
  constructor(readonly why: Broken) {
    super(why);
  }
}

const MOST_ROWS = 10_000;
const MOST_COLUMNS = 60;
const LONGEST = 1000;

export interface CellTable {
  /** Of the sheet in the workbook. Empty for other files. */
  name: string;
  rows: string[][];
}

/** Every visible sheet of a file as text. Many things are called "Excel": a workbook, a page of the
 * web, or text with tabs. Lines inside a cell stay apart. */
export async function readTables(file: Blob, onlyFirst = false): Promise<CellTable[]> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  const tables = (await tablesOf(bytes, onlyFirst)).map(({ name, rows }) => {
    const cut = rows.map((row) => row.slice(0, MOST_COLUMNS).map((cell) => cell.trim().slice(0, LONGEST)));
    while (cut.length > 0 && cut.at(-1)!.every((cell) => !cell)) cut.pop();
    return { name, rows: cut };
  });
  const found = tables.filter(({ rows }) => rows.length > 0);
  if (found.length === 0) throw new BrokenFile("unreadable");
  if (found.some(({ rows }) => rows.length > MOST_ROWS)) throw new BrokenFile("too_long");
  return found;
}

/** The first table, each cell in one line. The server decides what a bank means by it. */
export async function readStatement(file: Blob): Promise<string[][]> {
  const [first] = await readTables(file, true);
  return first!.rows.map((row) => row.map((cell) => cell.replace(/\s+/g, " ")));
}

const starts = (bytes: Uint8Array, ...signs: number[]) => signs.every((sign, place) => bytes[place] === sign);

async function tablesOf(bytes: Uint8Array, onlyFirst: boolean): Promise<CellTable[]> {
  if (starts(bytes, 0xd0, 0xcf, 0x11, 0xe0)) throw new BrokenFile("old_excel");
  if (starts(bytes, 0x25, 0x50, 0x44, 0x46)) throw new BrokenFile("pdf");
  if (starts(bytes, 0x50, 0x4b)) {
    try {
      return await readWorkbook(bytes, onlyFirst);
    } catch (error) {
      throw error instanceof BrokenFile ? error : new BrokenFile("unreadable");
    }
  }
  const text = decode(bytes);
  if (text.includes("\0")) throw new BrokenFile("unreadable");
  return [{ name: "", rows: /<table[\s>]/i.test(text) ? readPage(text) : parseCsv(text) }];
}

function decode(bytes: Uint8Array): string {
  if (starts(bytes, 0xff, 0xfe)) return new TextDecoder("utf-16le").decode(bytes);
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    return new TextDecoder("windows-1252").decode(bytes);
  }
}

/** Nothing of the page runs or loads. It is only taken apart. */
function readPage(text: string): string[][] {
  const page = new DOMParser().parseFromString(text, "text/html");
  return [...page.querySelectorAll("tr")]
    .filter((row) => !row.querySelector("table"))
    .map((row) =>
      [...row.querySelectorAll("th, td")].flatMap((cell) => [
        cell.textContent,
        // A cell over several columns would move the others to the left.
        ...Array<string>(Math.min(MOST_COLUMNS, Math.max(1, Number(cell.getAttribute("colspan")) || 1)) - 1).fill(""),
      ]),
    );
}

// An .xlsx file is a ZIP archive of XML files.

async function readWorkbook(bytes: Uint8Array, onlyFirst: boolean): Promise<CellTable[]> {
  const files = listArchive(bytes);
  const xml = async (name: string) => {
    const file = files.get(name);
    return file ? new DOMParser().parseFromString(await unpack(bytes, file), "text/xml") : null;
  };
  const every = (parent: Document | Element | null, tag: string) =>
    parent ? [...parent.getElementsByTagNameNS("*", tag)] : [];
  // Notes on how a word is spoken are not part of the text.
  const textOf = (parent: Element) =>
    every(parent, "t")
      .filter((part) => part.parentElement?.localName !== "rPh")
      .map((part) => part.textContent)
      .join("");

  const book = await xml("xl/workbook.xml");
  const links = await xml("xl/_rels/workbook.xml.rels");
  const shared = every(await xml("xl/sharedStrings.xml"), "si").map(textOf);
  const days = dayStyles(await xml("xl/styles.xml"), every);
  const since1904 = ["1", "true"].includes(every(book, "workbookPr")[0]?.getAttribute("date1904") ?? "");

  const rowsOf = (sheet: Document): string[][] => {
    const rows: string[][] = [];
    for (const row of every(sheet, "row")) {
      // Colours alone can reach to the last row that Excel has.
      if (every(row, "v").length === 0 && every(row, "is").length === 0) continue;
      // Empty rows are left out of the file, and the server names rows by their number.
      const number = Number(row.getAttribute("r")) || rows.length + 1;
      if (number > MOST_ROWS) throw new BrokenFile("too_long");
      while (rows.length < number) rows.push([]);
      const cells = rows[number - 1]!;
      for (const cell of every(row, "c")) {
        const place = columnOf(cell.getAttribute("r")) ?? cells.length;
        if (place >= MOST_COLUMNS) continue;
        while (cells.length <= place) cells.push("");
        const raw = every(cell, "v")[0]?.textContent ?? "";
        const kind = cell.getAttribute("t");
        cells[place] =
          kind === "s"
            ? (shared[Number(raw)] ?? "")
            : kind === "inlineStr"
              ? textOf(cell)
              : (kind && kind !== "n") || !raw
                ? raw
                : days.has(Number(cell.getAttribute("s") ?? 0))
                  ? asDay(Number(raw), since1904)
                  : asNumber(raw);
      }
    }
    return rows;
  };

  const tables: CellTable[] = [];
  for (const wanted of every(book, "sheet").filter((one) => !/hidden/i.test(one.getAttribute("state") ?? ""))) {
    const link = every(links, "Relationship").find((one) => one.getAttribute("Id") === wanted.getAttribute("r:id"));
    const target = link?.getAttribute("Target") ?? "worksheets/sheet1.xml";
    const sheet = await xml(target.startsWith("/") ? target.slice(1) : `xl/${target}`);
    // A sheet that holds only a chart has no rows.
    if (sheet) tables.push({ name: wanted.getAttribute("name") ?? "", rows: rowsOf(sheet) });
    if (onlyFirst && tables[0]?.rows.length) break;
  }
  return tables;
}

/** "AB12" is in column 27, counted from 0. */
function columnOf(place: string | null): number | null {
  const letters = /^[A-Z]+/.exec(place ?? "")?.[0];
  return letters ? [...letters].reduce((sum, letter) => sum * 26 + letter.charCodeAt(0) - 64, 0) - 1 : null;
}

/** Which styles show a number as a day. */
function dayStyles(styles: Document | null, every: (parent: Document | Element | null, tag: string) => Element[]): Set<number> {
  const own = new Map(
    every(styles, "numFmt").map((one) => [one.getAttribute("numFmtId"), one.getAttribute("formatCode") ?? ""]),
  );
  const found = new Set<number>();
  every(every(styles, "cellXfs")[0] ?? null, "xf").forEach((style, place) => {
    const id = style.getAttribute("numFmtId") ?? "0";
    const format = (own.get(id) ?? "").replace(/"[^"]*"|\[[^\]]*\]|\\./g, "");
    if ((Number(id) >= 14 && Number(id) <= 22) || /[dy]/i.test(format)) found.add(place);
  });
  return found;
}

/** Excel counts days, and believes that 1900 was a leap year. */
function asDay(days: number, since1904: boolean): string {
  const first = since1904 ? Date.UTC(1904, 0, 1) : Date.UTC(1899, 11, 30);
  const day = new Date(first + Math.floor(days) * 86_400_000);
  return Number.isNaN(day.getTime()) ? String(days) : day.toISOString().slice(0, 10);
}

/** Excel keeps 1234.56 as 1234.5599999999999, and long numbers as 4.12345678901E11. */
function asNumber(raw: string): string {
  if (/^-?\d+(\.\d{1,2})?$/.test(raw)) return raw;
  const value = Number(raw);
  if (Number.isNaN(value)) return raw;
  return Number.isInteger(value) ? BigInt(value).toString() : String(Number(value.toPrecision(15)));
}

interface Packed {
  packed: boolean;
  start: number;
  size: number;
}

function listArchive(bytes: Uint8Array): Map<string, Packed> {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  let end = bytes.length - 22;
  while (end >= 0 && view.getUint32(end, true) !== 0x06054b50) end--;
  if (end < 0) throw new BrokenFile("unreadable");
  const found = new Map<string, Packed>();
  let at = view.getUint32(end + 16, true);
  for (let left = view.getUint16(end + 10, true); left > 0; left--) {
    const [name, extra, note] = [28, 30, 32].map((place) => view.getUint16(at + place, true)) as [number, number, number];
    const local = view.getUint32(at + 42, true);
    found.set(new TextDecoder().decode(bytes.subarray(at + 46, at + 46 + name)), {
      packed: view.getUint16(at + 10, true) === 8,
      size: view.getUint32(at + 20, true),
      start: local + 30 + view.getUint16(local + 26, true) + view.getUint16(local + 28, true),
    });
    at += 46 + name + extra + note;
  }
  return found;
}

// A small file can hold very much of the same.
const MOST_BYTES = 60_000_000;

async function unpack(bytes: Uint8Array, { packed, start, size }: Packed): Promise<string> {
  const part = bytes.slice(start, start + size);
  if (!packed) return new TextDecoder().decode(part);
  const reader = new Response(part).body!.pipeThrough(new DecompressionStream("deflate-raw")).getReader();
  const text = new TextDecoder();
  let found = "";
  let read = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return found + text.decode();
    read += value.length;
    if (read > MOST_BYTES) throw new BrokenFile("too_long");
    found += text.decode(value, { stream: true });
  }
}
