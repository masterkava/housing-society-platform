import type { Schemas } from "@hsp/api-client";
import { isNothing } from "@hsp/domain";
import { Button } from "@hsp/ui-web";
import { type ReactNode, useEffect, useId, useState } from "react";

import { m, words } from "../../i18n";
import { type Person, PersonPicker } from "../person-picker";
import { useNodes } from "../queries";
import { type Account, type Deposit, type Fund, typedAmount } from "./shared";

type LineInput = Schemas["LineInput"];

export interface Row {
  key: string;
  account: string;
  fund: string;
  debit: string;
  credit: string;
  /** The deposit, or the person or company. */
  deposit: string;
  party: Person | null;
  building: string;
}

export const emptyRow = (fund: string): Row => ({
  key: crypto.randomUUID(),
  account: "",
  fund,
  debit: "",
  credit: "",
  deposit: "",
  party: null,
  building: "",
});

const shown = (amount: string) => (isNothing(amount) ? "" : amount);

export function rowOf(line: LineInput & { sub_ledger_name?: string | null }): Row {
  return {
    key: crypto.randomUUID(),
    account: line.account_id,
    fund: line.fund_id,
    debit: shown(String(line.debit ?? "")),
    credit: shown(String(line.credit ?? "")),
    deposit: line.sub_ledger_kind === "investment" ? (line.sub_ledger_id ?? "") : "",
    party:
      line.sub_ledger_kind === "party" && line.sub_ledger_id
        ? { id: line.sub_ledger_id, display_name: line.sub_ledger_name ?? "" }
        : null,
    building: line.cost_centre_id ?? "",
  };
}

/** Rows that nobody touched are not sent. */
export const filled = (rows: Row[]) => rows.filter((row) => row.account || row.debit.trim() || row.credit.trim());

export function lineOf(row: Row, accounts: Account[]): LineInput {
  const control = accounts.find((account) => account.id === row.account)?.control;
  const id = control === "investment" ? row.deposit : control === "party" ? row.party?.id : "";
  return {
    account_id: row.account,
    fund_id: row.fund,
    debit: typedAmount(row.debit),
    credit: typedAmount(row.credit),
    sub_ledger_kind: id && control ? control : null,
    sub_ledger_id: id || null,
    cost_centre_id: row.building || null,
  };
}

/** The value once nobody has typed for a moment, so that not every key asks the server. */
export function useSettled<T>(value: T, wait = 300): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), wait);
    return () => clearTimeout(timer);
  }, [value, wait]);
  return settled;
}

/** What the server says about one line, in the order of its fields. */
const problemsOf = (problems: Record<string, string>, place: number) =>
  Object.entries(problems).filter(([name]) => name.startsWith(`lines.${place}.`));

export function LineEditor(props: {
  rows: Row[];
  change: (rows: Row[]) => void;
  accounts: Account[];
  funds: Fund[];
  deposits: Deposit[];
  /** By the field in the request, such as "lines.0.fund_id". */
  problems: Record<string, string>;
  buildings?: boolean;
}) {
  const { rows, accounts, funds, deposits } = props;
  const id = useId();
  const nodes = useNodes().data ?? [];
  const usable = accounts.filter((account) => !account.heading && (account.active || rows.some((row) => row.account === account.id)));
  const general = funds.find((fund) => fund.general)?.id ?? "";
  const set = (key: string, part: Partial<Row>) =>
    props.change(rows.map((row) => (row.key === key ? { ...row, ...part } : row)));
  const sent = filled(rows);
  const cell = (row: Row, field: string, label: string) => {
    const place = sent.indexOf(row);
    const wrong = place >= 0 && Boolean(props.problems[`lines.${place}.${field}`]);
    return {
      "aria-label": m.ledger.line(label, rows.indexOf(row) + 1),
      "aria-invalid": wrong,
      "aria-describedby": wrong ? `${id}-${row.key}` : undefined,
    };
  };
  const about = (row: Row): ReactNode => {
    const control = accounts.find((account) => account.id === row.account)?.control;
    if (control === "party")
      return (
        <PersonPicker label={m.ledger.about} value={row.party} choose={(party) => set(row.key, { party })} />
      );
    if (control === "investment")
      return (
        <select
          {...cell(row, "sub_ledger_id", m.ledger.about)}
          value={row.deposit}
          onChange={(event) => {
            const deposit = deposits.find((one) => one.id === event.target.value);
            // A deposit belongs to one fund.
            set(row.key, { deposit: event.target.value, ...(deposit ? { fund: deposit.fund_id } : {}) });
          }}
        >
          <option value="">{m.ledger.chooseDeposit}</option>
          {deposits.map((deposit) => (
            <option key={deposit.id} value={deposit.id}>
              {deposit.reference}, {deposit.bank}
            </option>
          ))}
        </select>
      );
    return null;
  };
  return (
    <>
      <div className="scroll">
        <table className="line-editor">
          <thead>
            <tr>
              <th scope="col">{m.ledger.account}</th>
              <th scope="col">{m.ledger.fund}</th>
              <th scope="col">{m.ledger.debit}</th>
              <th scope="col">{m.ledger.credit}</th>
              <td />
            </tr>
          </thead>
          <tbody>
            {rows.map((row, number) => {
              const place = sent.indexOf(row);
              const wrong = place >= 0 ? problemsOf(props.problems, place) : [];
              return (
                <tr key={row.key}>
                  <td>
                    <select
                      {...cell(row, "account_id", m.ledger.account)}
                      value={row.account}
                      onChange={(event) => {
                        const account = accounts.find((one) => one.id === event.target.value);
                        // The balance account of a fund only takes money of that fund.
                        set(row.key, {
                          account: event.target.value,
                          deposit: "",
                          party: null,
                          ...(account?.fund_id ? { fund: account.fund_id } : {}),
                        });
                      }}
                    >
                      <option value="">{m.ledger.chooseAccount}</option>
                      {(["asset", "liability", "equity", "income", "expense"] as const).map((type) => (
                        <optgroup key={type} label={m.accountType[type]}>
                          {usable
                            .filter((account) => account.type === type)
                            .map((account) => (
                              <option key={account.id} value={account.id}>
                                {account.code} {account.name}
                              </option>
                            ))}
                        </optgroup>
                      ))}
                    </select>
                    {about(row)}
                    {props.buildings &&
                      nodes.length > 1 &&
                      accounts.find((account) => account.id === row.account)?.type === "expense" && (
                        <select
                          {...cell(row, "cost_centre_id", m.ledger.building)}
                          value={row.building}
                          onChange={(event) => set(row.key, { building: event.target.value })}
                        >
                          <option value="">{m.buildings.whole}</option>
                          {nodes.map((node) => (
                            <option key={node.id} value={node.id}>
                              {node.name}
                            </option>
                          ))}
                        </select>
                      )}
                    {wrong.length > 0 && (
                      <p id={`${id}-${row.key}`} className="field-error">
                        {[...new Set(wrong.map(([, code]) => words.fields[code] ?? words.fields.other))].join(". ")}
                      </p>
                    )}
                  </td>
                  <td>
                    <select
                      {...cell(row, "fund_id", m.ledger.fund)}
                      value={row.fund}
                      onChange={(event) => set(row.key, { fund: event.target.value })}
                    >
                      {funds
                        .filter((fund) => fund.active || fund.id === row.fund)
                        .map((fund) => (
                          <option key={fund.id} value={fund.id}>
                            {fund.name}
                          </option>
                        ))}
                    </select>
                  </td>
                  {(["debit", "credit"] as const).map((side) => (
                    <td key={side}>
                      <input
                        {...cell(row, side, m.ledger[side])}
                        className="figure"
                        inputMode="decimal"
                        autoComplete="off"
                        maxLength={24}
                        value={row[side]}
                        onChange={(event) => set(row.key, { [side]: event.target.value })}
                      />
                    </td>
                  ))}
                  <td>
                    <button
                      type="button"
                      className="as-link"
                      aria-label={m.ledger.removeLine(number + 1)}
                      onClick={() => props.change(rows.filter((one) => one.key !== row.key))}
                    >
                      {m.common.remove}
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <Button onClick={() => props.change([...rows, emptyRow(rows.at(-1)?.fund || general)])}>{m.ledger.addLine}</Button>
    </>
  );
}
