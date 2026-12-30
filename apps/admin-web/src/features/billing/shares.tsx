import type { Schemas } from "@hsp/api-client";
import { Button, Field } from "@hsp/ui-web";
import { useState } from "react";

import { useFormErrors } from "../../app/form";
import { m, words } from "../../i18n";
import { typedAmount } from "../books/shared";
import { type Flat, UnitPicker } from "../unit-picker";
import { type Account, holderText, owedText, useReceivables } from "./shared";

/** A part of a payment and whose it is. A flat that never had a bill has no account yet. */
export interface Share {
  flat: Flat;
  account: Account | null;
  amount: string;
}

/** With one flat, all of it is for that flat, and nobody has to type it twice. */
export const sharesOf = (shares: Share[], amount: string): Schemas["app__modules__payments__api__schemas__ShareInput"][] =>
  shares.map((share) => ({
    ...(share.account ? { account_id: share.account.id } : { unit_id: share.flat.id }),
    amount: shares.length === 1 ? amount : typedAmount(share.amount),
  }));

export function SharesEditor({ shares, change }: { shares: Share[]; change: (shares: Share[]) => void }) {
  const errors = useFormErrors();
  const accounts = useReceivables().data?.items ?? [];
  const [adding, setAdding] = useState(true);
  const several = shares.length > 1;
  const set = (place: number, part: Partial<Share>) =>
    change(shares.map((share, one) => (one === place ? { ...share, ...part } : share)));
  return (
    <div className="shares">
      {errors.shares && (
        <p className="field-error" role="alert">
          {words.fields[errors.shares] ?? words.fields.other}
        </p>
      )}
      {shares.map((share, place) => {
        const holders = accounts.filter((account) => account.flat === share.flat.label);
        return (
          <div className="share" key={share.flat.id}>
            <strong>{share.flat.label}</strong>
            {holders.length > 1 ? (
              <Field label={m.receipts.member}>
                {(field) => (
                  <select
                    {...field}
                    value={share.account?.id ?? ""}
                    onChange={(event) => set(place, { account: holders.find((one) => one.id === event.target.value) ?? null })}
                  >
                    {holders.map((account) => (
                      <option key={account.id} value={account.id}>
                        {holderText(account)}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
            ) : (
              <span>{share.account?.party_name}</span>
            )}
            {share.account && <span className="quiet">{owedText(share.account)}</span>}
            {several && (
              <Field label={m.receipts.part(share.flat.label)} error={errors[`shares.${place}.amount`]}>
                {(field) => (
                  <input
                    {...field}
                    inputMode="decimal"
                    required
                    value={share.amount}
                    onChange={(event) => set(place, { amount: event.target.value })}
                  />
                )}
              </Field>
            )}
            <Button
              aria-label={m.receipts.removeFlat(share.flat.label)}
              onClick={() => {
                change(shares.filter((one) => one !== share));
                if (shares.length === 1) setAdding(true);
              }}
            >
              {m.common.remove}
            </Button>
          </div>
        );
      })}
      {several && <p className="quiet">{m.receipts.partHelp}</p>}
      {adding ? (
        <UnitPicker
          name="shares.0"
          value={null}
          choose={(flat) => {
            if (!flat || shares.some((share) => share.flat.id === flat.id)) return;
            const holders = accounts.filter((account) => account.flat === flat.label);
            const account = holders.find((one) => !one.closed_to_bills_on) ?? holders[0] ?? null;
            change([...shares, { flat, account, amount: "" }]);
            setAdding(false);
          }}
        />
      ) : (
        <Button onClick={() => setAdding(true)}>{m.receipts.addFlat}</Button>
      )}
    </div>
  );
}
