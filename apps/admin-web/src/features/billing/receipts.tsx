import type { Schemas } from "@hsp/api-client";
import { formatDay, formatMoney, isNothing, today } from "@hsp/domain";
import { Badge, Button, Failure, Loading } from "@hsp/ui-web";
import { Link } from "@tanstack/react-router";
import { useDeferredValue, useState } from "react";

import { S, useMay, usePages, useRead, useSocietyId } from "../../app/api";
import { FormDialog, Pick, ReasonDialog, required, Text } from "../../app/form";
import { m } from "../../i18n";
import { Facts, Figure, useAccounts } from "../books/shared";
import { Paper } from "./bill";
import { type Share, SharesEditor, sharesOf } from "./shares";

type Payment = Schemas["PaymentView"];
type Show = keyof typeof m.receipts.show;

const TONES = {
  received: "good",
  cleared: "good",
  in_hand: "blue",
  unidentified: "warn",
  bounced: "bad",
  cancelled: "plain",
} as const;

export const receiptSearch = (search: Record<string, unknown>): { show?: Show } =>
  typeof search.show === "string" && search.show in m.receipts.show && search.show !== "all"
    ? { show: search.show as Show }
    : {};

const fromWhom = (payment: Payment) =>
  payment.receipts.map((one) => one.flat ?? one.member).join(", ") || payment.payer || m.receipts.nobody;

export function ReceiptsPage({ show = "all" }: { show?: Show | undefined }) {
  const societyId = useSocietyId();
  const mayRecord = useMay("payments.receipt.record");
  const [text, setText] = useState("");
  const search = useDeferredValue(text.trim());
  const waiting = useRead(["payments", "waiting"], (api, path) =>
    api.GET(`${S}/payments-waiting`, { params: { path } }),
  ).data;
  const query = usePages(["payments", show, search], (cursor) => (api, path) =>
    api.GET(`${S}/payments`, {
      params: { path, query: { show, limit: 50, ...(search ? { search } : {}), ...(cursor ? { cursor } : {}) } },
    }),
  );
  return (
    <>
      <div className="page-head">
        <h1>{m.receipts.title}</h1>
        {mayRecord && (
          <Link className="button main" to="/s/$societyId/receipts/new" params={{ societyId }}>
            {m.receipts.record}
          </Link>
        )}
      </div>
      <nav className="tabs" aria-label={m.receipts.title}>
        {(Object.keys(m.receipts.show) as Show[]).map((one) => (
          <Link
            key={one}
            to="/s/$societyId/receipts"
            params={{ societyId }}
            search={one === "all" ? {} : { show: one }}
            className="tab"
            aria-current={one === show ? "page" : undefined}
          >
            {m.receipts.show[one]}
            {one !== "all" && waiting && waiting[one] > 0 && <span className="count">{waiting[one]}</span>}
          </Link>
        ))}
      </nav>
      <input
        type="search"
        className="search"
        aria-label={m.receipts.search}
        placeholder={m.receipts.search}
        value={text}
        maxLength={60}
        onChange={(event) => setText(event.target.value)}
      />
      {query.isError && <Failure error={query.error} />}
      {query.isPending && <Loading />}
      {query.rows?.length === 0 && <p className="quiet">{m.receipts.none}</p>}
      {query.rows && query.rows.length > 0 && (
        <div className="scroll">
          <table className="figures-table">
            <thead>
              <tr>
                <th scope="col">{m.receipts.date}</th>
                <th scope="col">{m.receipts.from}</th>
                <th scope="col">{m.receipts.how}</th>
                <th scope="col">{m.receipts.state}</th>
                <th scope="col" className="figure">
                  {m.receipts.amount}
                </th>
              </tr>
            </thead>
            <tbody>
              {query.rows.map((payment) => (
                <tr key={payment.id}>
                  <td className="nowrap">{formatDay(payment.received_on)}</td>
                  <th scope="row">
                    <Link
                      to="/s/$societyId/receipts/payments/$paymentId"
                      params={{ societyId, paymentId: payment.id }}
                    >
                      {fromWhom(payment)}
                    </Link>
                    <span className="quiet under">{payment.receipts.map((one) => one.number).join(", ")}</span>
                  </th>
                  <td>
                    {m.method[payment.method]}
                    <span className="quiet under">{payment.reference}</span>
                  </td>
                  <td>
                    <Badge tone={TONES[payment.status]}>{m.paymentStatus[payment.status]}</Badge>
                  </td>
                  <Figure of={payment.amount} />
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {query.hasNextPage && (
        <Button busy={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
    </>
  );
}

/** Cash or bank accounts, by their names in the books. */
export function useMoney(kind: "cash" | "bank"): Record<string, string> {
  const accounts = useAccounts().data?.items ?? [];
  return Object.fromEntries(
    accounts.filter((one) => one.money === kind && one.active && !one.heading).map((one) => [one.id, one.name]),
  );
}

type Step = "clear" | "bounce" | "match" | "ask" | "cancel" | "refuse";

export function PaymentPage({ paymentId }: { paymentId: string }) {
  const societyId = useSocietyId();
  const [step, setStep] = useState<Step | null>(null);
  const query = useRead(["payments", "one", paymentId], (api, path) =>
    api.GET(`${S}/payments/{payment_id}`, { params: { path: { ...path, payment_id: paymentId } } }),
  );
  const accounts = useAccounts().data?.items;
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const payment = query.data;
  const day = (value: string | null) => value && formatDay(value);
  return (
    <>
      <Link to="/s/$societyId/receipts" params={{ societyId }} className="back">
        {m.receipts.title}
      </Link>
      <div className="page-head">
        <h1>{m.receipts.payment(m.method[payment.method], formatMoney(payment.amount))}</h1>
        <Badge tone={TONES[payment.status]}>{m.paymentStatus[payment.status]}</Badge>
      </div>
      {payment.cancel_asked && (
        <p className="notice warn">
          {payment.cancel_asked_by_me
            ? m.receipts.askedByMe(payment.cancel_reason ?? "")
            : m.receipts.asked(payment.cancel_asked_by, payment.cancel_reason ?? "")}
        </p>
      )}
      <section className="panel">
        <Facts
          items={[
            [m.receipts.received, day(payment.received_on)],
            [m.receipts.paidOn, payment.paid_on !== payment.received_on && day(payment.paid_on)],
            [payment.method === "cheque" ? m.receipts.cheque : m.receipts.transfer, payment.reference],
            [m.receipts.drawnOn, payment.bank_name],
            [m.receipts.chequeDate, day(payment.cheque_date)],
            [m.receipts.payer, payment.payer],
            [m.receipts.into, accounts?.find((one) => one.id === payment.money_account_id)?.name],
            [m.receipts.clearedLabel, day(payment.cleared_on)],
            [m.receipts.inBank, day(payment.in_bank_on)],
            [m.receipts.bouncedLabel, day(payment.bounced_on)],
            [m.receipts.bounceReason, payment.bounce_reason],
            [m.receipts.cancelledLabel, day(payment.cancelled_on)],
            [m.receipts.cancelReason, payment.status === "cancelled" && payment.cancel_reason],
            [m.receipts.note, payment.note],
          ]}
        />
        <p className="quiet spaced">
          {payment.recorded_by_me ? m.receipts.enteredByMe : m.receipts.entered(payment.recorded_by)}.
        </p>
      </section>
      {payment.receipts.length > 0 && (
        <section className="panel">
          <h2>{m.receipts.receiptsOf}</h2>
          <ul className="rows">
            {payment.receipts.map((receipt) => (
              <li key={receipt.id}>
                <span>
                  <Link to="/s/$societyId/receipts/$receiptId" params={{ societyId, receiptId: receipt.id }}>
                    {receipt.number}
                  </Link>
                  {" · "}
                  <Link to="/s/$societyId/dues/$accountId" params={{ societyId, accountId: receipt.account_id }}>
                    {[receipt.flat, receipt.member].filter(Boolean).join(", ")}
                  </Link>
                </span>
                <strong>{formatMoney(receipt.amount)}</strong>
                {!isNothing(receipt.advance) && (
                  <span className="quiet">{m.receipts.advanceOf(formatMoney(receipt.advance))}</span>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
      <Actions payment={payment} choose={setStep} />
      {step && <StepDialog payment={payment} step={step} close={() => setStep(null)} />}
    </>
  );
}

function Actions({ payment, choose }: { payment: Payment; choose: (step: Step) => void }) {
  const mayRecord = useMay("payments.receipt.record");
  const mayConfirm = useMay("payments.deposit.confirm");
  const mayCancel = useMay("payments.cancellation.approve");
  const counts = payment.status !== "bounced" && payment.status !== "cancelled";
  const inHand = payment.status === "in_hand" && !payment.cancel_asked;
  // The bank can still return a cheque after it had cleared.
  const canBounce = payment.method === "cheque" && counts && !payment.cancel_asked;
  return (
    <>
      <div className="actions">
        {payment.status === "unidentified" && mayRecord && !payment.cancel_asked && (
          <Button look="main" onClick={() => choose("match")}>
            {m.receipts.match}
          </Button>
        )}
        {inHand && mayConfirm && !payment.recorded_by_me && (
          <Button look="main" onClick={() => choose("clear")}>
            {m.receipts.clear}
          </Button>
        )}
        {canBounce && mayConfirm && (
          <Button onClick={() => choose("bounce")}>{m.receipts.bounce}</Button>
        )}
        {payment.cancel_asked && mayCancel && !payment.cancel_asked_by_me && (
          <>
            <Button look="main" onClick={() => choose("cancel")}>
              {m.receipts.cancel}
            </Button>
            <Button onClick={() => choose("refuse")}>{m.receipts.refuse}</Button>
          </>
        )}
        {counts && mayRecord && !payment.cancel_asked && (
          <Button onClick={() => choose("ask")}>{m.receipts.askCancel}</Button>
        )}
      </div>
      {inHand && mayConfirm && payment.recorded_by_me && <p className="quiet">{m.receipts.otherConfirms}</p>}
    </>
  );
}

function StepDialog({ payment, step, close }: { payment: Payment; step: Step; close: () => void }) {
  const params = { path: { society_id: useSocietyId(), payment_id: payment.id } };
  const banks = useMoney("bank");
  const [shares, setShares] = useState<Share[]>([]);
  switch (step) {
    case "clear":
      return (
        <FormDialog<Payment>
          title={m.receipts.clear}
          close={close}
          send={(values) => (api) =>
            api.POST(`${S}/payments/{payment_id}/clear`, {
              params,
              body: { on: required(values, "on"), bank_account_id: required(values, "bank_account_id") },
            })
          }
        >
          <Text name="on" label={m.receipts.clearedOn} type="date" required defaultValue={today()} />
          <Pick name="bank_account_id" label={m.receipts.bank} options={banks} />
        </FormDialog>
      );
    case "bounce":
      return (
        <FormDialog<Payment>
          title={m.receipts.bounce}
          look="danger"
          submit={m.receipts.bounce}
          close={close}
          send={(values) => (api) =>
            api.POST(`${S}/payments/{payment_id}/bounce`, {
              params,
              body: {
                on: required(values, "on"),
                reason: required(values, "reason"),
                charge: values.get("charge") === "on",
              },
            })
          }
        >
          <p>{m.receipts.bounceHelp}</p>
          <Text name="on" label={m.receipts.clearedOn} type="date" required defaultValue={today()} />
          <Text name="reason" label={m.receipts.bounceReason} required minLength={3} maxLength={500} />
          <label className="tick">
            <input type="checkbox" name="charge" defaultChecked />
            {m.receipts.bounceCharge}
          </label>
        </FormDialog>
      );
    case "match":
      return (
        <FormDialog<Payment>
          title={m.receipts.match}
          submit={m.receipts.give}
          wide
          close={close}
          send={() => (api) =>
            api.POST(`${S}/payments/{payment_id}/match`, { params, body: { shares: sharesOf(shares, payment.amount) } })
          }
        >
          <p>{m.receipts.matchHelp}</p>
          <SharesEditor shares={shares} change={setShares} />
        </FormDialog>
      );
    case "cancel":
      return (
        <FormDialog<Payment>
          title={m.receipts.cancel}
          look="danger"
          submit={m.receipts.cancel}
          close={close}
          send={() => (api) => api.POST(`${S}/payments/{payment_id}/cancel`, { params })}
        >
          <p>{payment.cancel_reason}</p>
          <p>{m.receipts.cancelHelp}</p>
        </FormDialog>
      );
    default:
      return (
        <ReasonDialog<Payment>
          title={step === "ask" ? m.receipts.askCancel : m.receipts.refuse}
          submit={step === "ask" ? m.receipts.askCancel : m.receipts.refuse}
          {...(step === "ask" ? { help: m.receipts.askCancelHelp } : {})}
          close={close}
          send={(reason) => (api) =>
            api.POST(`${S}/payments/{payment_id}/${step === "ask" ? "request-cancel" : "refuse-cancel"}`, {
              params,
              body: { reason },
            })
          }
        />
      );
  }
}

export function ReceiptPage({ receiptId }: { receiptId: string }) {
  const societyId = useSocietyId();
  const query = useRead(["payments", "receipt", receiptId], (api, path) =>
    api.GET(`${S}/receipts/{receipt_id}`, { params: { path: { ...path, receipt_id: receiptId } } }),
  );
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const receipt = query.data;
  const day = (value: string | null) => value && formatDay(value);
  return (
    <>
      <Link to="/s/$societyId/receipts" params={{ societyId }} className="back">
        {m.receipts.title}
      </Link>
      <div className="page-head no-print">
        <Badge tone={TONES[receipt.status]}>{m.paymentStatus[receipt.status]}</Badge>
        <Button onClick={() => window.print()}>{m.ledger.print}</Button>
      </div>
      <Paper title={m.receipt.title} number={receipt.number}>
        {(receipt.status === "bounced" || receipt.status === "cancelled") && (
          <p className="notice bad">{m.receipt.void}</p>
        )}
        <p className="paper-amount">{formatMoney(receipt.amount)}</p>
        <Facts
          items={[
            [m.receipt.from, receipt.member],
            [m.receipt.flat, receipt.flat],
            [m.bill.date, day(receipt.receipt_date)],
            [m.receipt.how, m.method[receipt.method]],
            [receipt.method === "cheque" ? m.receipts.cheque : m.receipts.transfer, receipt.reference],
            [m.receipts.drawnOn, receipt.bank_name],
            [m.receipts.chequeDate, day(receipt.cheque_date)],
            [m.receipts.payer, receipt.payer],
            [m.receipt.advance, !isNothing(receipt.advance) && formatMoney(receipt.advance)],
          ]}
        />
        {receipt.payment_total !== receipt.amount && (
          <p className="spaced">{m.receipt.of(formatMoney(receipt.payment_total))}.</p>
        )}
        {receipt.status === "in_hand" && <p className="spaced">{m.receipt.subject}</p>}
        <p className="quiet spaced">{m.receipt.computer}</p>
      </Paper>
    </>
  );
}
