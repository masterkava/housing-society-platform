import type { Schemas } from "@hsp/api-client";
import { formatAmount, isNothing } from "@hsp/domain";
import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

import { S, useMay, useRead, useSocietyId } from "../../app/api";
import { m } from "../../i18n";

export type Account = Schemas["AccountView"];
export type Fund = Schemas["FundView"];
export type Deposit = Schemas["DepositView"];
export type Year = Schemas["YearView"];
export type Period = Schemas["PeriodView"];
type Line = Schemas["LineView"];

export const useYears = () =>
  useRead(["books", "years"], (api, path) => api.GET(`${S}/financial-years`, { params: { path } }), useMay("accounting.period.read"));

export const useAccounts = () =>
  useRead(["books", "accounts"], (api, path) => api.GET(`${S}/accounts`, { params: { path } }), useMay("accounting.journal.read"));

export const useFunds = () =>
  useRead(["books", "funds"], (api, path) => api.GET(`${S}/funds`, { params: { path } }), useMay("accounting.journal.read"));

export const useDeposits = () =>
  useRead(["books", "deposits"], (api, path) => api.GET(`${S}/deposits`, { params: { path } }), useMay("accounting.journal.read"));

export const useOpening = () =>
  useRead(
    ["books", "opening"],
    (api, path) => api.GET(`${S}/opening-balance`, { params: { path } }),
    useMay("accounting.journal.read"),
  );

/** "April 2026", or the name of the time for the auditor's entries. */
export const periodName = (period: Period) =>
  period.kind === "adjustment"
    ? m.books.adjustments
    : `${m.months[Number(period.starts_on.slice(5, 7)) - 1]} ${period.starts_on.slice(0, 4)}`;

/** The year that a statement is about unless somebody chooses: the one we are in, or the last. */
export const yearOf = (years: Year[], day: string) =>
  years.find((year) => year.starts_on <= day && day <= year.ends_on) ?? years[0];

/** All digits are equally wide, so that they stand below each other. In this typeface that would
 * make commas as wide as digits too, so they are left out of it. */
export const Amount = ({ of }: { of: string }) =>
  formatAmount(of)
    .split(/([.,])/)
    .map((part, place) => (place % 2 ? <span key={place}>{part}</span> : part));

/** A figure in a column. In a ledger an empty side stays empty, in a statement it is a zero. */
export function Figure({ of, blank = false }: { of: string; blank?: boolean }) {
  return <td className="figure">{!(blank && isNothing(of)) && <Amount of={of} />}</td>;
}

/** Debit minus credit, said the way that account books say it. */
export function Balance({ of }: { of: string }) {
  if (isNothing(of)) return <Amount of="0.00" />;
  return (
    <>
      <Amount of={of.replace("-", "")} /> <abbr title={of.startsWith("-") ? m.ledger.credit : m.ledger.debit}>{of.startsWith("-") ? m.ledger.cr : m.ledger.dr}</abbr>
    </>
  );
}

/** Takes what people type, such as "1,250". The server judges it. */
export const typedAmount = (text: string) => text.replace(/[\s,₹]/g, "") || "0";

/** Books that nobody started have nothing to show on the other pages. */
export function NotStarted() {
  const params = { societyId: useSocietyId() };
  return (
    <div className="empty">
      <h2>{m.books.notStarted}</h2>
      <p>{m.books.notStartedHelp}</p>
      <Link className="button plain" to="/s/$societyId/books" params={params}>
        {m.booksNav.books}
      </Link>
    </div>
  );
}

export function LinesTable({ lines, added = 0 }: { lines: Line[]; added?: number }) {
  const societyId = useSocietyId();
  return (
    <div className="scroll">
      <table className="figures-table">
        <thead>
          <tr>
            <th scope="col">{m.ledger.account}</th>
            <th scope="col">{m.ledger.fund}</th>
            <th scope="col" className="figure">
              {m.ledger.debit}
            </th>
            <th scope="col" className="figure">
              {m.ledger.credit}
            </th>
          </tr>
        </thead>
        <tbody>
          {lines.map((line, place) => (
            <tr key={place}>
              <th scope="row">
                <Link to="/s/$societyId/accounts/$accountId" params={{ societyId, accountId: line.account_id }}>
                  {line.account_code} {line.account_name}
                </Link>
                {line.sub_ledger_name && <span className="quiet"> {line.sub_ledger_name}</span>}
                {place >= lines.length - added && <span className="quiet"> {m.voucher.addedLine}</span>}
              </th>
              <td>{line.fund_name}</td>
              <Figure of={line.debit} blank />
              <Figure of={line.credit} blank />
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Facts({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="facts">
      {items.map(
        ([name, value]) =>
          value && (
            <div key={name}>
              <dt>{name}</dt>
              <dd>{value}</dd>
            </div>
          ),
      )}
    </dl>
  );
}
