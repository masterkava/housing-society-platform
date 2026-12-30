import type { Schemas } from "@hsp/api-client";
import { formatDay } from "@hsp/domain";
import { useState } from "react";

import { S, useMay, useRead } from "../../app/api";
import { m } from "../../i18n";

export type Bill = Schemas["BillView"];
export type Payment = Schemas["VendorPaymentView"];
export type Vendor = Schemas["VendorView"];
export type Choices = Schemas["ChoicesView"];

export const useChoices = () =>
  useRead(["expenses", "choices"], (api, path) => api.GET(`${S}/expense-choices`, { params: { path } }));

export const useVendors = () =>
  useRead(["expenses", "vendors"], (api, path) => api.GET(`${S}/vendors`, { params: { path } }));

export const useWaiting = () =>
  useRead(["expenses", "waiting"], (api, path) => api.GET(`${S}/expenses-waiting`, { params: { path } }), useMay("expenses.invoice.read"));

export const named = (items: { id: string; name: string }[]) =>
  Object.fromEntries(items.map((one) => [one.id, one.name]));

/** The kinds of work that tax is kept back for, and none. */
export const ruleOptions = (choices: Choices) => ({
  "": m.vendorBills.tdsNone,
  ...Object.fromEntries(choices.tds_rules.map((rule) => [rule.key, `${rule.name} (${rule.section})`])),
});

export const AMOUNT = /^\d+(\.\d{1,2})?$/;

type Decided = Pick<
  Bill,
  "prepared_by" | "prepared_by_me" | "approved_by" | "seconded_by" | "alone" | "second_reasons"
>;

export const whyTwo = (reasons: Bill["second_reasons"]) =>
  m.decided.needsSecond(reasons.map((one) => m.decided.reasons[one]).join(m.decided.and));

/** Who entered it and who agreed, in one sentence. */
export function WhoDecided({ of }: { of: Decided }) {
  const parts = [
    of.prepared_by_me ? m.decided.preparedByMe : m.decided.prepared(of.prepared_by),
    of.approved_by && (of.alone ? m.decided.alone : m.decided.approved(of.approved_by)),
    of.seconded_by && m.decided.seconded(of.seconded_by),
  ];
  return <p className="quiet spaced">{parts.filter(Boolean).join(", ")}.</p>;
}

/** Somebody wants a posted document to be cancelled. */
export function CancelAsked({ of }: { of: Pick<Bill, "cancel_asked" | "cancel_asked_by" | "cancel_asked_by_me" | "cancel_reason" | "cancel_on"> }) {
  if (!of.cancel_asked) return null;
  const reason = [of.cancel_reason, of.cancel_on && formatDay(of.cancel_on)].filter(Boolean).join(", ");
  return (
    <p className="notice warn">
      {of.cancel_asked_by_me ? m.decided.askedCancelByMe(reason) : m.decided.askedCancel(of.cancel_asked_by, reason)}
    </p>
  );
}

/** Every other content is another request. The same content twice is one, for example after the
 * connection was lost. */
export function useKeyFor() {
  const [sent, setSent] = useState({ body: "", key: "" });
  return (body: unknown) => {
    const text = JSON.stringify(body);
    const key = sent.body === text ? sent.key : crypto.randomUUID();
    setSent({ body: text, key });
    return { "idempotency-key": key };
  };
}

/** Whether to offer approval to the person who entered it. The server compares the amount. */
export const useMayAlone = (mine: boolean) =>
  useRead(["expenses", "policy"], (api, path) => api.GET(`${S}/expense-policy`, { params: { path } }), mine).data?.alone_up_to != null;
