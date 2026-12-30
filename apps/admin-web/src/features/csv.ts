import type { Schemas } from "@hsp/api-client";

type Row = Schemas["ImportRow"];

/** The columns of the template, in order. The heading in the file is the English one. */
export const COLUMNS = {
  flat: "Flat",
  building: "Building",
  floor: "Floor",
  kind: "Kind",
  part: "Owner tenant or family",
  name: "Name",
  phone: "Mobile number",
  email: "Email",
  since: "Since",
  share: "Share",
  lives_here: "Lives here",
  relationship: "Relationship",
  member_class: "Kind of member",
  register_number: "Member number",
  holder_order: "Holder order",
  certificate_number: "Certificate number",
  certificate_shares: "Shares",
} as const satisfies Partial<Record<keyof Row, string>>;

type Column = keyof typeof COLUMNS;

const plain = (text: string) => text.toLowerCase().replace(/[^a-z]/g, "");
const NAMES = new Map(Object.entries(COLUMNS).map(([key, title]) => [plain(title), key as Column]));

/** Reads what Excel and Google Sheets save as CSV: quotes, line breaks inside them, and a semicolon
 * or tab where the computer uses one. */
export function parseCsv(text: string): string[][] {
  const source = text.replace(/^\uFEFF/, "");
  // A bank writes its own name and address above the table, so the first line may have no sign.
  const top = source.split("\n", 60);
  const most = (sign: string) => Math.max(...top.map((line) => line.split(sign).length));
  const comma = ["\t", ";", ","].reduce((best, sign) => (most(sign) > most(best) ? sign : best));
  const rows: string[][] = [[]];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < source.length; i++) {
    const sign = source[i]!;
    if (quoted) {
      if (sign !== '"') cell += sign;
      else if (source[i + 1] === '"') cell += source[++i];
      else quoted = false;
    } else if (sign === '"') quoted = true;
    else if (sign === comma || sign === "\n") {
      rows.at(-1)!.push(cell.trim());
      cell = "";
      if (sign === "\n") rows.push([]);
    } else cell += sign;
  }
  rows.at(-1)!.push(cell.trim());
  return rows;
}

export interface Sheet {
  rows: Row[];
  /** For each row, its line in the spreadsheet. */
  lines: number[];
  /** Headings that belong to no column. */
  unknown: string[];
  /** Columns that must be there and are not. */
  missing: string[];
}

export function readSheet(text: string): Sheet {
  const [head = [], ...body] = parseCsv(text);
  const columns = head.map((title) => NAMES.get(plain(title)));
  const rows: Row[] = [];
  const lines: number[] = [];
  body.forEach((cells, index) => {
    if (cells.every((cell) => !cell)) return;
    const row: Partial<Record<Column, unknown>> = {};
    columns.forEach((column, place) => {
      const cell = cells[place];
      if (column && cell) row[column] = asValue(column, cell);
    });
    // The server checks every value, and says what is wrong with which row.
    rows.push(row as Row);
    lines.push(index + 2);
  });
  return {
    rows,
    lines,
    unknown: head.filter((title, place) => title && !columns[place]),
    missing: (["flat", "part", "name"] as const).filter((key) => !columns.includes(key)).map((key) => COLUMNS[key]),
  };
}

function asValue(column: Column, cell: string): unknown {
  switch (column) {
    case "since":
      return asDay(cell);
    case "lives_here":
      return /^(yes|y|true|1)$/i.test(cell) ? true : /^(no|n|false|0)$/i.test(cell) ? false : cell;
    case "holder_order":
    case "certificate_shares":
      return /^\d+$/.test(cell) ? Number(cell) : cell;
    case "kind":
    case "part":
    case "relationship":
    case "member_class":
      return cell.toLowerCase().replace(/[\s-]+/g, "_");
    case "share":
      return cell.replace(/\s/g, "");
    default:
      return cell;
  }
}

/** "3/12/2019" is the third of December, as everybody in India writes it. */
function asDay(cell: string): string {
  const [, day, month, year] = /^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$/.exec(cell) ?? [];
  return year ? `${year}-${month!.padStart(2, "0")}-${day!.padStart(2, "0")}` : cell;
}

/** With invented people, so that nobody has to read a manual first. */
export const TEMPLATE = [
  Object.values(COLUMNS).join(","),
  "A-101,Tower A,1,Flat,Owner,Asha Example,9000000001,asha@example.com,12/03/2019,1/2,Yes,,Member,1,1,C-1,10",
  "A-101,Tower A,1,Flat,Owner,Bimal Example,,,12/03/2019,1/2,Yes,Spouse,Joint,2,2,C-1,10",
  "A-102,Tower A,1,Flat,Owner,Chitra Example,9000000002,,01/07/2021,,No,,Member,3,1,C-2,10",
  "A-102,Tower A,1,Flat,Tenant,Devan Example,9000000003,,01/06/2026,,,,,,,,",
  "A-102,Tower A,1,Flat,Family,Esha Example,,,01/06/2026,,,Spouse,,,,,",
].join("\r\n");
