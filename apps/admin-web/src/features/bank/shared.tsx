import type { Schemas } from "@hsp/api-client";
import { formatDay, formatMoney } from "@hsp/domain";
import { Badge } from "@hsp/ui-web";

import { S, useMay, useRead } from "../../app/api";
import { m } from "../../i18n";

export type BankAccount = Schemas["BankAccountView"];
export type StatementLine = Schemas["StatementLineView"];
export type BookItem = Schemas["BookItemView"];
export type Reconciliation = Schemas["ReconciliationSummary"];

export const useBankAccounts = () =>
  useRead(["bank", "accounts"], (api, path) => api.GET(`${S}/bank-accounts`, { params: { path } }), useMay("payments.statement.read"));

export const useBankAccount = (account_id: string) =>
  useRead(["bank", "account", account_id], (api, path) =>
    api.GET(`${S}/bank-accounts/{account_id}`, { params: { path: { ...path, account_id } } }),
  );

/** "₹3,500 in". The word says it, because a sign or a colour is easily missed. */
export const moved = (amount: string) =>
  amount.startsWith("-") ? m.bank.amountOut(formatMoney(amount.slice(1))) : m.bank.amountIn(formatMoney(amount));

/** One movement, on either side. Who or what comes first, because that is what people look for. */
export function Movement(props: {
  on: string;
  amount: string;
  text: string;
  who?: string | null | undefined;
  reference?: string | null | undefined;
}) {
  return (
    <span className="movement">
      <strong>{props.who ?? props.text}</strong>
      <span className="money">{moved(props.amount)}</span>
      <span className="quiet">
        {[formatDay(props.on), props.who && props.text, props.reference].filter(Boolean).join(" · ")}
      </span>
    </span>
  );
}

const TONES = { submitted: "warn", completed: "good", returned: "bad", withdrawn: "plain", reopened: "plain" } as const;

export const StatusBadge = ({ status }: { status: Reconciliation["status"] }) => (
  <Badge tone={TONES[status]}>{m.bank.status[status]}</Badge>
);
