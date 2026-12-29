import type { Schemas } from "@hsp/api-client";

import { parseCsv } from "../csv";
import { typedAmount } from "./shared";

export type Due = Schemas["DueInput-Output"];

const COLUMNS = {
  flat: "Flat",
  due_on: "Due on",
  reference: "Old bill",
  fund: "Fund",
  principal: "Charges",
  interest: "Interest",
  tax: "GST",
} as const satisfies Record<keyof Due, string>;
const NEEDED = ["flat", "due_on", "fund", "principal"] as const;

const plain = (text: string) => text.toLowerCase().replace(/[^a-z]/g, "");

/** "10/3/2026" is the tenth of March, as everybody in India writes it. */
function asDay(cell: string): string {
  const [, day, month, year] = /^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$/.exec(cell) ?? [];
  return year ? `${year}-${month!.padStart(2, "0")}-${day!.padStart(2, "0")}` : cell;
}

/** The server judges every value. Here only the shape of the file counts. */
export function readDues(text: string): { rows: Due[]; missing: string[] } {
  const [head = [], ...body] = parseCsv(text);
  const place = (key: keyof Due) => head.findIndex((cell) => plain(cell) === plain(COLUMNS[key]));
  const missing = NEEDED.filter((key) => place(key) < 0).map((key) => COLUMNS[key]);
  if (missing.length) return { rows: [], missing };
  const rows = body
    .filter((cells) => cells.some(Boolean))
    .map((cells) => {
      const cell = (key: keyof Due) => cells[place(key)] ?? "";
      return {
        flat: cell("flat"),
        due_on: asDay(cell("due_on")),
        reference: cell("reference") || null,
        fund: cell("fund"),
        principal: typedAmount(cell("principal")),
        interest: typedAmount(cell("interest")),
        tax: typedAmount(cell("tax")),
      };
    });
  return { rows, missing };
}

export const DUES_TEMPLATE = [
  Object.values(COLUMNS).join(","),
  'A-101,10/03/2026,MAR/0101,General,"5,200.00",0,0',
  'A-201,10/12/2025,DEC/0201,General,"7,400.00",850.00,0',
  'A-201,10/03/2026,MAR/0201,Sinking fund,"1,500.00",0,0',
].join("\r\n");
