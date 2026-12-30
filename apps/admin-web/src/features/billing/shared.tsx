import type { Schemas } from "@hsp/api-client";
import { formatDay, formatMoney } from "@hsp/domain";
import { useState } from "react";

import { S, useMay, useRead } from "../../app/api";
import { m } from "../../i18n";

export type Head = Schemas["ChargeHeadView"];
export type Account = Schemas["ReceivableAccountView"];

export const useHeads = () =>
  useRead(["billing", "heads"], (api, path) => api.GET(`${S}/charge-heads`, { params: { path } }), useMay("billing.account.read"));

export const useReceivables = () =>
  useRead(["dues"], (api, path) => api.GET(`${S}/receivable-accounts`, { params: { path } }), useMay("billing.account.read"));

/** The first day of the month that is `ahead` months after the one of `day`. */
export function monthAfter(day: string, ahead: number): string {
  const count = Number(day.slice(0, 4)) * 12 + Number(day.slice(5, 7)) - 1 + ahead;
  return `${Math.floor(count / 12)}-${String((count % 12) + 1).padStart(2, "0")}-01`;
}

/** "October 2026", or "October to December 2026". */
export function spanName(starts_on: string, months = 1): string {
  const last = monthAfter(starts_on, months - 1);
  const name = (day: string) => m.months[Number(day.slice(5, 7)) - 1]!;
  const year = (day: string) => day.slice(0, 4);
  if (months === 1) return m.span.one(name(starts_on), year(starts_on));
  if (year(starts_on) === year(last)) return m.span.sameYear(name(starts_on), name(last), year(last));
  return m.span.twoYears(name(starts_on), year(starts_on), name(last), year(last));
}

/** Months to choose from, around the one of `day`. */
export const monthOptions = (day: string, before: number, after: number): Record<string, string> =>
  Object.fromEntries(
    Array.from({ length: before + after + 1 }, (_, place) => monthAfter(day, place - before)).map((one) => [one, spanName(one)]),
  );

/** One key for each opening of a form, so that sending it twice does it once. */
export const useOnce = () => useState(() => crypto.randomUUID())[0];

export const owedText = (account: Account) =>
  account.advance !== "0.00" ? m.receipts.ahead(formatMoney(account.advance)) : m.receipts.owes(formatMoney(account.owed));

/** Who is behind an account. The owner of an earlier time still has one until everything is paid. */
export const holderText = (account: Account) =>
  account.closed_to_bills_on
    ? `${account.party_name} (${m.dues.former.toLowerCase()}, ${formatDay(account.closed_to_bills_on)})`
    : account.party_name;
