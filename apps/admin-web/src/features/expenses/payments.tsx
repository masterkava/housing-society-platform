import type { Schemas } from "@hsp/api-client";
import { fieldErrors, formatDay, formatMoney, isNothing, today } from "@hsp/domain";
import { Badge, Button, Failure, Loading } from "@hsp/ui-web";
import { Link, useNavigate } from "@tanstack/react-router";
import { useState } from "react";

import { S, useChange, useMay, usePages, useRead, useSocietyId } from "../../app/api";
import { entry, FormDialog, FormErrors, Pick, ReasonDialog, required, Text, useFormErrors } from "../../app/form";
import { m, words } from "../../i18n";
import { Facts, Figure, typedAmount } from "../books/shared";
import { CancelActions, CancelFields, EntryLink } from "./bills";
import { CancelAsked, type Choices, named, type Payment, ruleOptions, useChoices, useKeyFor, useMayAlone, useVendors, useWaiting, type Vendor, WhoDecided, whyTwo } from "./shared";

type Show = keyof typeof m.vendorPayments.show;
type Method = Payment["method"];

const TONES = {
  submitted: "warn",
  seconding: "warn",
  approved: "blue",
  paid: "good",
  refused: "plain",
  withdrawn: "plain",
  cancelled: "bad",
} as const;

export const vendorPaymentSearch = (search: Record<string, unknown>): { show?: Show } =>
  typeof search.show === "string" && search.show in m.vendorPayments.show && search.show !== "all"
    ? { show: search.show as Show }
    : {};

export function VendorPaymentsPage({ show = "all" }: { show?: Show | undefined }) {
  const societyId = useSocietyId();
  const params = { societyId };
  const mayPrepare = useMay("expenses.payment.prepare");
  const waiting = useWaiting().data;
  const query = usePages(["expenses", "payments", show], (cursor) => (api, path) =>
    api.GET(`${S}/vendor-payments`, { params: { path, query: { show, limit: 50, ...(cursor ? { cursor } : {}) } } }),
  );
  const count = (one: Show) =>
    !waiting ? 0 : one === "waiting" ? waiting.payments + waiting.payments_second : one === "to_pay" ? waiting.to_pay : 0;
  return (
    <>
      <div className="page-head">
        <h1>{m.vendorPayments.title}</h1>
        {mayPrepare && (
          <Link className="button main" to="/s/$societyId/vendor-payments/new" params={params}>
            {m.vendorPayments.add}
          </Link>
        )}
      </div>
      <p className="lead">{m.vendorPayments.lead}</p>
      <nav className="tabs" aria-label={m.vendorPayments.title}>
        {(Object.keys(m.vendorPayments.show) as Show[]).map((one) => (
          <Link
            key={one}
            to="/s/$societyId/vendor-payments"
            params={params}
            search={one === "all" ? {} : { show: one }}
            className="tab"
            aria-current={one === show ? "page" : undefined}
          >
            {m.vendorPayments.show[one]}
            {count(one) > 0 && <span className="count">{count(one)}</span>}
          </Link>
        ))}
      </nav>
      {query.isError && <Failure error={query.error} />}
      {query.isPending && <Loading />}
      {query.rows?.length === 0 && <p className="quiet">{m.vendorPayments.none}</p>}
      {query.rows && query.rows.length > 0 && (
        <div className="scroll">
          <table className="figures-table">
            <thead>
              <tr>
                <th scope="col">{m.vendorPayments.whom}</th>
                <th scope="col">{m.vendorPayments.kindLabel}</th>
                <th scope="col">{m.vendorBills.state}</th>
                <th scope="col" className="figure">
                  {m.vendorPayments.net}
                </th>
              </tr>
            </thead>
            <tbody>
              {query.rows.map((payment) => (
                <tr key={payment.id}>
                  <th scope="row">
                    <Link to="/s/$societyId/vendor-payments/$paymentId" params={{ societyId, paymentId: payment.id }}>
                      {payment.vendor ?? m.vendorPayments.government}
                    </Link>
                    <span className="quiet under">{payment.purpose}</span>
                  </th>
                  <td>
                    {m.vendorPayments.kind[payment.kind]}
                    <span className="quiet under">{m.method[payment.method]}</span>
                  </td>
                  <td>
                    <Badge tone={TONES[payment.status]}>{m.vendorPayments.status[payment.status]}</Badge>
                    <span className="quiet under">{payment.paid_on && formatDay(payment.paid_on)}</span>
                  </td>
                  <Figure of={payment.net} />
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

// One payment

type Step = "approve" | "second" | "reject" | "record" | "ask" | "cancel" | "keep";

export function VendorPaymentPage({ paymentId }: { paymentId: string }) {
  const societyId = useSocietyId();
  const [step, setStep] = useState<Step | null>(null);
  const query = useRead(["expenses", "payment", paymentId], (api, path) =>
    api.GET(`${S}/vendor-payments/{payment_id}`, { params: { path: { ...path, payment_id: paymentId } } }),
  );
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const payment = query.data;
  const { status } = payment;
  return (
    <>
      <Link to="/s/$societyId/vendor-payments" params={{ societyId }} className="back">
        {m.vendorPayments.title}
      </Link>
      <div className="page-head">
        <h1>
          {payment.vendor ?? m.vendorPayments.government}, {formatMoney(payment.net)}
        </h1>
        <Badge tone={TONES[status]}>{m.vendorPayments.status[status]}</Badge>
      </div>
      {(status === "submitted" || status === "seconding") && payment.second_reasons.length > 0 && (
        <p className="notice warn">{whyTwo(payment.second_reasons)}</p>
      )}
      {status === "refused" && payment.decision_reason && (
        <p className="notice warn">{m.decided.sentBack(payment.decision_reason)}</p>
      )}
      <CancelAsked of={payment} />
      <section className="panel">
        <Facts
          items={[
            [m.vendorPayments.purpose, payment.purpose],
            [m.vendorPayments.kindLabel, m.vendorPayments.kind[payment.kind]],
            [m.vendorPayments.method, m.method[payment.method]],
            [m.vendorPayments.from, payment.money_account],
            [m.vendorPayments.fund, payment.fund],
            [m.vendorPayments.amount, !isNothing(payment.tds) && formatMoney(payment.amount)],
            [m.vendorPayments.tds, !isNothing(payment.tds) && formatMoney(payment.tds)],
            [m.vendorPayments.net, formatMoney(payment.net)],
            [m.vendorPayments.paidOn, payment.paid_on && formatDay(payment.paid_on)],
            [payment.kind === "tax" ? m.vendorPayments.challan : m.vendorPayments.reference[payment.method], payment.reference],
            [m.vendorPayments.number, payment.number],
          ]}
        />
        <WhoDecided of={payment} />
      </section>
      {payment.settles.length > 0 && (
        <div className="scroll">
          <table className="figures-table">
            <caption>{m.vendorPayments.settles}</caption>
            <tbody>
              {payment.settles.map((one, place) => (
                <tr key={place}>
                  <th scope="row">
                    {one.label ?? m.vendorPayments.opening}
                    {one.side === "retention" && <span className="quiet"> {m.vendorPayments.retention}</span>}
                  </th>
                  <td>{one.fund}</td>
                  <Figure of={one.amount} />
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {payment.vendor_id && payment.method === "bank_transfer" && (status === "approved" || status === "submitted") && (
        <WhereTo vendorId={payment.vendor_id} />
      )}
      {payment.entry_id && <EntryLink entryId={payment.entry_id} />}
      <Actions payment={payment} choose={setStep} />
      {step && <StepDialog payment={payment} step={step} close={() => setStep(null)} />}
    </>
  );
}

/** The confirmed account, so that nobody copies one from an email. */
function WhereTo({ vendorId }: { vendorId: string }) {
  const societyId = useSocietyId();
  const bank = useRead(["expenses", "bank", vendorId], (api, path) =>
    api.GET(`${S}/vendors/{vendor_id}/bank-details`, { params: { path: { ...path, vendor_id: vendorId } } }),
  );
  if (!bank.data) return null;
  const { approved } = bank.data;
  if (!approved)
    return (
      <p className="notice warn">
        {m.vendorPayments.noBank}{" "}
        <Link to="/s/$societyId/vendors/$vendorId" params={{ societyId, vendorId }}>
          {m.vendors.bank}
        </Link>
      </p>
    );
  return (
    <section className="panel">
      <h2>{m.vendorPayments.bankTitle}</h2>
      <Facts
        items={[
          [m.vendors.holder, approved.holder],
          [m.vendors.account, approved.account],
          [m.vendors.ifsc, approved.ifsc],
        ]}
      />
    </section>
  );
}

function Actions({ payment, choose }: { payment: Payment; choose: (step: Step) => void }) {
  const mayPrepare = useMay("expenses.payment.prepare");
  const mayApprove = useMay("expenses.payment.approve");
  const maySecond = useMay("expenses.payment.second");
  const drop = useChange<Payment>(() => (api, path) =>
    api.POST(`${S}/vendor-payments/{payment_id}/withdraw`, { params: { path: { ...path, payment_id: payment.id } } }),
  );
  const { status } = payment;
  const mine = status === "submitted" && mayApprove && payment.prepared_by_me;
  const alone = useMayAlone(mine);
  const first = status === "submitted" && mayApprove && (!mine || alone);
  const second = status === "seconding" && maySecond && !payment.approved_by_me;
  return (
    <>
      {drop.isError && <Failure error={drop.error} />}
      <div className="actions">
        {(first || second) && (
          <Button look="main" onClick={() => choose(first ? "approve" : "second")}>
            {first ? m.vendorPayments.approve : m.vendorPayments.second}
          </Button>
        )}
        {(first || second) && !payment.prepared_by_me && (
          <Button onClick={() => choose("reject")}>{m.vendorPayments.reject}</Button>
        )}
        {status === "approved" && mayPrepare && (
          <Button look="main" onClick={() => choose("record")}>
            {m.vendorPayments.record}
          </Button>
        )}
        {(status === "submitted" || status === "seconding" || status === "approved") && mayPrepare && (
          <Button busy={drop.isPending} onClick={() => drop.mutate()}>
            {m.vendorPayments.drop}
          </Button>
        )}
        <CancelActions of={payment} open={status === "paid"} mayAsk={mayPrepare} mayDecide={mayApprove} choose={choose} />
      </div>
      {mine && !alone && <p className="quiet">{m.decided.needsOther}</p>}
    </>
  );
}

function StepDialog({ payment, step, close }: { payment: Payment; step: Step; close: () => void }) {
  const params = { path: { society_id: useSocietyId(), payment_id: payment.id } };
  if (step === "record")
    return (
      <FormDialog<Payment>
        title={m.vendorPayments.record}
        close={close}
        send={(values) => (api) =>
          api.POST(`${S}/vendor-payments/{payment_id}/record-paid`, {
            params,
            body: { paid_on: required(values, "paid_on"), reference: entry(values, "reference") },
          })
        }
      >
        <p>{m.vendorPayments.recordHelp}</p>
        <Text name="paid_on" label={m.vendorPayments.paidOn} type="date" required defaultValue={today()} max={today()} />
        <Text
          name="reference"
          label={payment.kind === "tax" ? m.vendorPayments.challan : m.vendorPayments.reference[payment.method]}
          maxLength={60}
          required={payment.method !== "cash"}
        />
      </FormDialog>
    );
  if (step === "ask")
    return (
      <FormDialog<Payment>
        title={m.decided.askCancel}
        close={close}
        send={(values) => (api) =>
          api.POST(`${S}/vendor-payments/{payment_id}/request-cancel`, {
            params,
            body: { on: required(values, "on"), reason: required(values, "reason") },
          })
        }
      >
        <CancelFields />
      </FormDialog>
    );
  if (step === "reject" || step === "keep") {
    const title = step === "reject" ? m.vendorPayments.reject : m.decided.keep;
    return (
      <ReasonDialog<Payment>
        title={title}
        submit={title}
        close={close}
        send={(reason) => (api) =>
          api.POST(`${S}/vendor-payments/{payment_id}/${step === "reject" ? "reject" : "refuse-cancel"}`, { params, body: { reason } })
        }
      />
    );
  }
  const title = { approve: m.vendorPayments.approve, second: m.vendorPayments.second, cancel: m.decided.cancel }[step];
  return (
    <FormDialog<Payment>
      title={title}
      submit={title}
      close={close}
      {...(step === "cancel" ? { look: "danger" as const } : {})}
      send={() => (api) => api.POST(`${S}/vendor-payments/{payment_id}/${step}`, { params })}
    >
      <p>
        <strong>{payment.vendor ?? m.vendorPayments.government}</strong>, {formatMoney(payment.net)}
      </p>
      <p>{step === "cancel" ? m.decided.askCancelHelp : m.vendorPayments.approveHelp}</p>
    </FormDialog>
  );
}

// A new payment

/** Cash or bank, and the account that fits. */
export function HowToPay({ choices }: { choices: Choices }) {
  const [method, setMethod] = useState<Method>("bank_transfer");
  return (
    <div className="pair">
      <Pick
        name="method"
        label={m.vendorPayments.method}
        options={m.method}
        value={method}
        onChange={(event) => setMethod(event.target.value as Method)}
      />
      <Pick
        key={method === "cash" ? "cash" : "bank"}
        name="money_account_id"
        label={m.vendorPayments.from}
        options={named(method === "cash" ? choices.cash : choices.banks)}
      />
    </div>
  );
}

export function NewPaymentPage({ vendorId }: { vendorId?: string | undefined }) {
  const choices = useChoices();
  const vendors = useVendors();
  const failed = choices.error ?? vendors.error;
  if (failed) return <Failure error={failed} />;
  if (!choices.data || !vendors.data) return <Loading />;
  return <PaymentForm choices={choices.data} vendors={vendors.data.items} first={vendorId ?? ""} />;
}

function PaymentForm({ choices, vendors, first }: { choices: Choices; vendors: Vendor[]; first: string }) {
  const societyId = useSocietyId();
  const navigate = useNavigate();
  const [kind, setKind] = useState<"bills" | "advance">("bills");
  const [vendorId, setVendorId] = useState(first);
  const vendor = vendors.find((one) => one.id === vendorId);
  const keyFor = useKeyFor();
  const save = useChange<Payment, Schemas["VendorPaymentInput"]>(
    (body) => (api, path) => api.POST(`${S}/vendor-payments`, { params: { path, header: keyFor(body) }, body }),
    (saved) => void navigate({ to: "/s/$societyId/vendor-payments/$paymentId", params: { societyId, paymentId: saved.id } }),
  );
  const read = (values: FormData): Schemas["VendorPaymentInput"] => ({
    kind,
    method: required(values, "method") as Method,
    money_account_id: required(values, "money_account_id"),
    purpose: required(values, "purpose"),
    vendor_id: vendorId,
    ...(kind === "bills"
      ? {
          items: [...values.keys()].flatMap((key) => {
            const amount = key.startsWith(ITEM) && entry(values, key);
            return amount ? [{ item_id: key.slice(ITEM.length), amount: typedAmount(amount) }] : [];
          }),
        }
      : {
          fund_id: required(values, "fund_id"),
          amount: typedAmount(required(values, "amount")),
          tds_rule: entry(values, "tds_rule"),
        }),
  });
  return (
    <div className="narrow-page">
      <Link to="/s/$societyId/vendor-payments" params={{ societyId }} className="back">
        {m.vendorPayments.title}
      </Link>
      <h1>{m.vendorPayments.add}</h1>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          save.mutate(read(new FormData(event.currentTarget)));
        }}
      >
        <FormErrors value={fieldErrors(save.error)}>
          <section className="panel">
            <div className="pair">
              <Pick
                name="vendor_id"
                label={m.vendorPayments.whom}
                options={{ "": m.vendorBills.chooseVendor, ...named(vendors) }}
                value={vendorId}
                required
                onChange={(event) => {
                  save.reset();
                  setVendorId(event.target.value);
                }}
              />
              <Pick
                name="kind"
                label={m.vendorPayments.kindLabel}
                options={{ bills: m.vendorPayments.kind.bills, advance: m.vendorPayments.kind.advance }}
                value={kind}
                onChange={(event) => {
                  save.reset();
                  setKind(event.target.value as "bills" | "advance");
                }}
              />
            </div>
            {vendor && kind === "bills" && <Owed key={vendor.id} vendorId={vendor.id} />}
            {vendor && kind === "advance" && (
              <div key={vendor.id}>
                <div className="pair">
                  <Text name="amount" label={m.vendorPayments.amount} inputMode="decimal" required maxLength={20} />
                  <Pick name="fund_id" label={m.vendorPayments.fund} options={named(choices.funds)} />
                </div>
                <Pick
                  name="tds_rule"
                  label={m.vendorPayments.advanceTds}
                  help={m.vendorPayments.advanceHelp}
                  options={ruleOptions(choices)}
                  defaultValue={vendor.tds_rule ?? ""}
                />
              </div>
            )}
          </section>
          <section className="panel">
            <HowToPay choices={choices} />
            <Text
              key={vendor?.id}
              name="purpose"
              label={m.vendorPayments.purpose}
              required
              defaultValue={vendor ? m.vendorPayments.purposeOf(vendor.name) : ""}
            />
          </section>
          {save.isError && <Failure error={save.error} />}
          <div className="actions">
            <Button type="submit" look="main" busy={save.isPending}>
              {m.vendorPayments.handIn}
            </Button>
          </div>
        </FormErrors>
      </form>
    </div>
  );
}

const ITEM = "item:";

/** Everything that is owed to one vendor. What nobody else has asked for yet is filled in. */
function Owed({ vendorId }: { vendorId: string }) {
  const wrong = useFormErrors().items;
  const query = useRead(["expenses", "payables", vendorId], (api, path) =>
    api.GET(`${S}/payables`, { params: { path, query: { vendor_id: vendorId } } }),
  );
  if (query.isError) return <Failure error={query.error} />;
  if (!query.data) return <Loading />;
  if (query.data.items.length === 0) return <p>{m.vendorPayments.nothingOwed}</p>;
  return (
    <fieldset className="stack">
      <legend>{m.vendorPayments.owed}</legend>
      <p className="quiet">{m.vendorPayments.leaveOut}</p>
      <ul className="rows">
        {query.data.items.map((one) => {
          const name = one.reference ?? m.vendorPayments.opening;
          return (
            <li key={one.id}>
              <span>
                <strong>{name}</strong> {one.side === "retention" && <Badge tone="blue">{m.vendorPayments.retention}</Badge>}
                <span className="quiet under">
                  {one.fund}, {m.vendorPayments.due(formatDay(one.due_on))}, {m.vendorPayments.ofUnpaid(formatMoney(one.unpaid))}
                </span>
              </span>
              <input
                className="figure"
                inputMode="decimal"
                autoComplete="off"
                maxLength={20}
                size={12}
                aria-label={m.vendorPayments.payNowOf(name)}
                name={ITEM + one.id}
                // Money that is held back is paid on purpose, never by accident.
                defaultValue={one.side === "payable" && !isNothing(one.free) ? one.free : ""}
              />
              {one.free !== one.unpaid && <span className="quiet">{m.vendorPayments.waitingElse(formatMoney(one.free))}</span>}
            </li>
          );
        })}
      </ul>
      {wrong && <p className="field-error">{words.fields[wrong] ?? words.fields.other}</p>}
    </fieldset>
  );
}
