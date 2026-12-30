import type { Schemas } from "@hsp/api-client";
import { formatMoney, isNothing } from "@hsp/domain";

import { m } from "../../i18n";
import { Figure } from "../books/shared";

type Figures = Omit<Schemas["FiguresView"], "tds_base" | "rounding"> & { tds_base?: string; rounding?: string };

/** From what was bought to what leaves the bank. Parts that are nothing are not shown. */
export function BillFigures({ figures }: { figures: Figures }) {
  const minus = (amount: string) => (isNothing(amount) ? amount : `-${amount}`);
  const rows: [string, string][] = [
    [m.vendorBills.taxable, figures.taxable],
    [m.vendorBills.gst, figures.gst],
    [m.vendorBills.rounding, figures.rounding ?? "0.00"],
    [figures.tds_base ? m.vendorBills.tds(formatMoney(figures.tds_base)) : m.vendorBills.tdsPlain, minus(figures.tds)],
    [m.vendorBills.retention, minus(figures.retention)],
    [m.vendorBills.advanceUsed, minus(figures.advance_used)],
  ];
  const line = ([name, amount]: [string, string]) =>
    !isNothing(amount) && (
      <tr key={name}>
        <th scope="row">{name}</th>
        <Figure of={amount} />
      </tr>
    );
  return (
    <div className="scroll">
      <table className="figures-table">
        <caption>{m.vendorBills.comesTo}</caption>
        <tbody>
          {rows.slice(0, 3).map(line)}
          <tr className="sum">
            <th scope="row">{m.vendorBills.total}</th>
            <Figure of={figures.total} />
          </tr>
          {rows.slice(3).map(line)}
          <tr className="sum last">
            <th scope="row">{m.vendorBills.payable}</th>
            <Figure of={figures.payable} />
          </tr>
        </tbody>
      </table>
    </div>
  );
}

export function BillWarnings({ preview }: { preview: Schemas["BillPreview"] }) {
  if (preview.warnings.length === 0) return null;
  return (
    <ul className="notice warn">
      {preview.warnings.map(({ code, amount, name }) => (
        <li key={`${code}-${name}`}>{m.vendorBills.warnings[code]?.(formatMoney(amount ?? "0.00"), name ?? "")}</li>
      ))}
    </ul>
  );
}
