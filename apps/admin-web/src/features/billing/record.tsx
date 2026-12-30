import type { Schemas } from "@hsp/api-client";
import { ApiError, fieldErrors, today } from "@hsp/domain";
import { Button, Failure } from "@hsp/ui-web";
import { Link, useNavigate } from "@tanstack/react-router";
import { useState } from "react";

import { S, useChange, useSocietyId } from "../../app/api";
import { entry, FormErrors, Pick, required, Text } from "../../app/form";
import { m } from "../../i18n";
import { typedAmount } from "../books/shared";
import { useMoney } from "./receipts";
import { type Share, SharesEditor, sharesOf } from "./shares";

type Payment = Schemas["PaymentView"];
type Method = Payment["method"];

export function RecordPage() {
  const societyId = useSocietyId();
  const navigate = useNavigate();
  const [method, setMethod] = useState<Method>("bank_transfer");
  const [shares, setShares] = useState<Share[]>([]);
  const cash = useMoney("cash");
  const banks = useMoney("bank");
  // Every other content is another request. The same content twice is one, for example after the
  // connection was lost.
  const [sent, setSent] = useState({ body: "", key: "" });
  const save = useChange<Payment, Schemas["PaymentInput"]>(
    (body) => (api, path) => {
      const text = JSON.stringify(body);
      const key = sent.body === text ? sent.key : crypto.randomUUID();
      setSent({ body: text, key });
      return api.POST(`${S}/payments`, { params: { path, header: { "idempotency-key": key } }, body });
    },
    (payment) =>
      void navigate(
        payment.receipts.length === 1
          ? { to: "/s/$societyId/receipts/$receiptId", params: { societyId, receiptId: payment.receipts[0]!.id } }
          : { to: "/s/$societyId/receipts/payments/$paymentId", params: { societyId, paymentId: payment.id } },
      ),
  );
  const looks = save.error instanceof ApiError && save.error.code === "payments.looks_recorded";
  const read = (values: FormData): Schemas["PaymentInput"] => {
    const amount = typedAmount(required(values, "amount"));
    return {
      method,
      amount,
      received_on: required(values, "received_on"),
      paid_on: entry(values, "paid_on"),
      shares: sharesOf(shares, amount),
      payer: entry(values, "payer"),
      reference: entry(values, "reference"),
      bank_name: entry(values, "bank_name"),
      cheque_date: entry(values, "cheque_date"),
      money_account_id: entry(values, "money_account_id"),
      note: entry(values, "note"),
      not_the_same: false,
    };
  };
  return (
    <div className="narrow-page">
      <Link to="/s/$societyId/receipts" params={{ societyId }} className="back">
        {m.receipts.title}
      </Link>
      <h1>{m.receipts.record}</h1>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          save.mutate(read(new FormData(event.currentTarget)));
        }}
      >
        <FormErrors value={fieldErrors(save.error)}>
          <section className="panel">
            <h2>{m.receipts.forWhom}</h2>
            {method === "bank_transfer" && <p className="quiet">{m.receipts.forWhomTransferHelp}</p>}
            <SharesEditor shares={shares} change={setShares} />
          </section>
          <section className="panel">
            <div className="pair">
              <Pick
                name="method"
                label={m.receipts.method}
                options={m.method}
                value={method}
                onChange={(event) => {
                  save.reset();
                  setMethod(event.target.value as Method);
                }}
              />
              <Text name="amount" label={m.receipts.amount} inputMode="decimal" required maxLength={20} />
            </div>
            <div className="pair roomy" key={method}>
              <Text name="received_on" label={m.receipts.received} type="date" required defaultValue={today()} max={today()} />
              {method === "bank_transfer" && (
                <Text name="paid_on" label={m.receipts.paidOn} help={m.receipts.paidOnHelp} type="date" defaultValue={today()} max={today()} />
              )}
              {method === "cheque" && (
                <>
                  <Text name="reference" label={m.receipts.cheque} inputMode="numeric" maxLength={40} />
                  <Text name="cheque_date" label={m.receipts.chequeDate} type="date" />
                  <Text name="bank_name" label={m.receipts.drawnOn} maxLength={100} />
                </>
              )}
              {method === "bank_transfer" && <Text name="reference" label={m.receipts.transfer} maxLength={40} />}
              {method === "cash" && <Pick name="money_account_id" label={m.receipts.into} options={cash} />}
              {method === "bank_transfer" && <Pick name="money_account_id" label={m.receipts.into} options={banks} />}
            </div>
            <Text name="payer" label={m.receipts.payer} help={m.receipts.payerHelp} maxLength={100} />
            <Text name="note" label={m.receipts.note} maxLength={500} />
          </section>
          {method === "cheque" && <p className="quiet">{m.receipts.chequeHelp}</p>}
          {looks ? (
            <div className="notice warn" role="alert">
              <p>
                <strong>{m.receipts.looks}</strong>
              </p>
              <p>{m.receipts.looksHelp}</p>
              <Button busy={save.isPending} onClick={() => save.mutate({ ...save.variables!, not_the_same: true })}>
                {m.receipts.another}
              </Button>
            </div>
          ) : (
            save.isError && <Failure error={save.error} />
          )}
          <div className="actions">
            <Button type="submit" look="main" busy={save.isPending}>
              {m.receipts.give}
            </Button>
          </div>
        </FormErrors>
      </form>
    </div>
  );
}
