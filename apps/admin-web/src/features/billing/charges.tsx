import type { Schemas } from "@hsp/api-client";
import { formatDay, formatMoney, isNothing, today } from "@hsp/domain";
import { Badge, Button, Failure, Loading } from "@hsp/ui-web";
import { useState } from "react";

import { S, useMay, useRead } from "../../app/api";
import { entry, FormDialog, Pick, required, Text } from "../../app/form";
import { m } from "../../i18n";
import { Facts, NotStarted, typedAmount, useAccounts, useFunds, useYears } from "../books/shared";
import { plainPercent } from "./bill";
import { PriceDialog } from "./price-dialog";
import { inWords, onlyWhom, type Price } from "./rules";
import { type Head, monthOptions, spanName, useHeads } from "./shared";

type Policy = Schemas["PolicyView"];
type Input = Schemas["PolicyInput"];

export function ChargesPage() {
  const years = useYears();
  if (years.data?.items.length === 0)
    return (
      <>
        <h1>{m.charges.title}</h1>
        <NotStarted />
      </>
    );
  return (
    <>
      <h1>{m.charges.title}</h1>
      <p className="lead">{m.charges.lead}</p>
      <HowItBills />
      <Heads />
    </>
  );
}

/** The one that holds on a day, of a list that begins with the latest. */
const holding = <T extends { starts_on: string }>(rows: T[], day: string) => rows.find((one) => one.starts_on <= day);

function HowItBills() {
  const mayManage = useMay("billing.charge.manage");
  const [changing, setChanging] = useState(false);
  const query = useRead(["billing", "policies"], (api, path) => api.GET(`${S}/billing-policies`, { params: { path } }));
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} />;
  const { items, interest_cap_percent } = query.data;
  const now = holding(items, today());
  const later = items.filter((one) => one.starts_on > today());
  return (
    <section className={`panel ${items.length === 0 ? "next" : ""}`}>
      <div className="page-head">
        <h2>{m.charges.how}</h2>
        {mayManage && (
          <Button look={items.length ? "plain" : "main"} onClick={() => setChanging(true)}>
            {items.length ? m.common.change : m.charges.howSet}
          </Button>
        )}
      </div>
      {items.length === 0 && <p>{m.charges.howNone}</p>}
      {now && <PolicyFacts policy={now} />}
      {later.map((one) => (
        <div key={one.id}>
          <h3>{m.charges.later(formatDay(one.starts_on))}</h3>
          <PolicyFacts policy={one} />
        </div>
      ))}
      {changing && (
        <PolicyDialog
          before={items[0]}
          cap={interest_cap_percent}
          close={() => setChanging(false)}
        />
      )}
    </section>
  );
}

function PolicyFacts({ policy }: { policy: Policy }) {
  return (
    <>
      <Facts
        items={[
          [m.charges.months, m.charges.monthsOf[policy.months]],
          [m.charges.dueDays, m.charges.days(policy.due_days)],
          [m.charges.graceDays, m.charges.days(policy.grace_days)],
          [
            m.bills.interest,
            isNothing(policy.interest_percent) ? m.common.none : m.charges.perYear(plainPercent(policy.interest_percent)),
          ],
          [m.charges.order, m.charges.orders[policy.settling_order]],
          [m.charges.gst, m.charges.gsts[policy.gst_method ?? ""]],
          [m.charges.bounce, !isNothing(policy.bounce_charge) && formatMoney(policy.bounce_charge)],
          [m.charges.payNote, policy.payment_note],
        ]}
      />
      {policy.round_to_rupee && <p className="quiet">{m.charges.rounded}.</p>}
      <p className="quiet">
        {m.charges.from(formatDay(policy.starts_on))}. {m.charges.decided(policy.decision)}
      </p>
    </>
  );
}

function PolicyDialog({ before, cap, close }: { before: Policy | undefined; cap: string | null; close: () => void }) {
  const start = before && { ...before, interest_percent: plainPercent(before.interest_percent) };
  return (
    <FormDialog<Policy>
      title={m.charges.how}
      wide
      close={close}
      send={(values) => (api, path) =>
        api.POST(`${S}/billing-policies`, {
          params: { path },
          body: {
            starts_on: required(values, "starts_on"),
            months: Number(required(values, "months")) as Input["months"],
            due_days: Number(required(values, "due_days")),
            grace_days: Number(required(values, "grace_days")),
            interest_percent: typedAmount(required(values, "interest_percent")),
            settling_order: required(values, "settling_order") as Input["settling_order"],
            round_to_rupee: values.get("round_to_rupee") === "on",
            gst_method: entry(values, "gst_method") as Input["gst_method"] & string,
            bounce_charge: typedAmount(required(values, "bounce_charge")),
            payment_note: entry(values, "payment_note"),
            decision: required(values, "decision"),
          },
        })
      }
    >
      <div className="pair">
        <Pick
          name="starts_on"
          label={m.charges.startsOn}
          options={monthOptions(today(), 11, 12)}
          defaultValue={`${today().slice(0, 7)}-01`}
        />
        <Pick name="months" label={m.charges.months} options={m.charges.monthsOf} defaultValue={String(start?.months ?? 1)} />
      </div>
      <div className="pair">
        <Text name="due_days" label={m.charges.dueDays} help={m.charges.dueDaysHelp} type="number" min={0} max={120} required defaultValue={start?.due_days ?? 15} />
        <Text name="grace_days" label={m.charges.graceDays} type="number" min={0} max={120} required defaultValue={start?.grace_days ?? 0} />
      </div>
      <div className="pair">
        <Text
          name="interest_percent"
          label={m.charges.interest}
          help={[m.charges.interestHelp, cap && m.charges.interestCap(plainPercent(cap))].filter(Boolean).join(" ")}
          inputMode="decimal"
          required
          maxLength={10}
          defaultValue={start?.interest_percent ?? "0"}
        />
        <Pick name="settling_order" label={m.charges.order} options={m.charges.orders} defaultValue={start?.settling_order ?? "principal_first"} />
      </div>
      <Pick name="gst_method" label={m.charges.gst} help={m.charges.gstHelp} options={m.charges.gsts} defaultValue={start?.gst_method ?? ""} />
      <Text name="bounce_charge" label={m.charges.bounce} inputMode="decimal" required maxLength={20} defaultValue={start?.bounce_charge ?? "0"} />
      <Text name="payment_note" label={m.charges.payNote} help={m.charges.payNoteHelp} maxLength={1000} defaultValue={start?.payment_note ?? ""} />
      <label className="tick">
        <input type="checkbox" name="round_to_rupee" defaultChecked={start?.round_to_rupee ?? false} />
        {m.charges.round}
      </label>
      <Text name="decision" label={m.charges.decision} required minLength={3} maxLength={500} />
    </FormDialog>
  );
}

type Step = { what: "add" } | { what: "change" | "price" | "readings"; head: Head };

function Heads() {
  const mayManage = useMay("billing.charge.manage");
  const [step, setStep] = useState<Step | null>(null);
  const query = useHeads();
  const funds = new Map(useFunds().data?.items.map((fund) => [fund.id, fund.name]));
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} />;
  const heads = query.data.items;
  const close = () => setStep(null);
  return (
    <section className="panel">
      <div className="page-head">
        <h2>{m.charges.heads}</h2>
        {mayManage && (
          <Button look={heads.length ? "plain" : "main"} onClick={() => setStep({ what: "add" })}>
            {m.charges.add}
          </Button>
        )}
      </div>
      {heads.length === 0 && <p className="quiet">{m.charges.none}</p>}
      {heads.map((head) => {
        const now = holding(head.prices, today());
        const later = head.prices.filter((price) => price.starts_on > today());
        const earlier = head.prices.filter((price) => price.starts_on <= today() && price !== now);
        const reads = head.prices.some((price) => price.rule.method === "quantity" && price.rule.counted === "reading");
        return (
          <article className="entry" key={head.id} aria-label={head.name}>
            <h3>
              {head.name} {!head.active && <Badge tone="plain">{m.charges.retired}</Badge>}
            </h3>
            <p className="quiet">{[m.charges.purposes[head.purpose], funds.get(head.fund_id)].filter(Boolean).join(", ")}</p>
            {head.active && !now && later.length === 0 && <p>{m.charges.noPrice}</p>}
            {now && <PriceText price={now} heads={heads} />}
            {later.map((price) => (
              <PriceText key={price.id} price={price} heads={heads} />
            ))}
            {earlier.length > 0 && (
              <details>
                <summary>{m.charges.earlier}</summary>
                {earlier.map((price) => (
                  <PriceText key={price.id} price={price} heads={heads} />
                ))}
              </details>
            )}
            {mayManage && (
              <div className="row-actions">
                {head.active && (
                  <button type="button" className="as-link" aria-label={`${m.charges.setPrice}: ${head.name}`} onClick={() => setStep({ what: "price", head })}>
                    {m.charges.setPrice}
                  </button>
                )}
                {reads && (
                  <button type="button" className="as-link" aria-label={`${m.charges.readings}: ${head.name}`} onClick={() => setStep({ what: "readings", head })}>
                    {m.charges.readings}
                  </button>
                )}
                <button type="button" className="as-link" aria-label={m.charges.change(head.name)} onClick={() => setStep({ what: "change", head })}>
                  {m.common.change}
                </button>
              </div>
            )}
          </article>
        );
      })}
      {step?.what === "add" && <HeadDialog position={heads.length + 1} close={close} />}
      {step?.what === "change" && <HeadDialog head={step.head} position={step.head.position} close={close} />}
      {step?.what === "price" && <PriceDialog head={step.head} heads={heads} close={close} />}
      {step?.what === "readings" && <ReadingsDialog head={step.head} close={close} />}
    </section>
  );
}

function PriceText({ price, heads }: { price: Price; heads: Head[] }) {
  return (
    <p>
      <strong>{inWords(price, heads)}</strong>
      <span className="quiet under">
        {[
          onlyWhom(price),
          (price.starts_on > today() ? m.charges.later : m.charges.from)(formatDay(price.starts_on)) +
            (price.ends_on ? ` ${m.charges.until(formatDay(price.ends_on))}` : ""),
          m.charges.decided(price.decision),
        ]
          .filter(Boolean)
          .join(". ")}
      </span>
    </p>
  );
}

function HeadDialog({ head, position, close }: { head?: Head; position: number; close: () => void }) {
  const funds = useFunds().data?.items.filter((fund) => fund.active) ?? [];
  const accounts = useAccounts().data?.items ?? [];
  const [fundId, setFundId] = useState(head?.fund_id ?? funds.find((fund) => fund.general)?.id ?? "");
  const direct = funds.find((fund) => fund.id === fundId)?.treatment === "direct";
  return (
    <FormDialog<Head>
      title={head ? m.charges.change(head.name) : m.charges.add}
      submit={head ? m.common.save : m.common.add}
      close={close}
      send={(values) => (api, path) => {
        const body: Schemas["ChargeHeadInput"] = {
          name: required(values, "name"),
          purpose: required(values, "purpose") as Head["purpose"],
          fund_id: fundId,
          income_account_id: entry(values, "income_account_id"),
          bears_interest: values.get("bears_interest") === "on",
          counts_for_gst: values.get("counts_for_gst") === "on",
          position: Number(required(values, "position")),
          active: head ? values.get("active") === "on" : true,
        };
        return head
          ? api.PUT(`${S}/charge-heads/{head_id}`, {
              params: { path: { ...path, head_id: head.id } },
              body: { ...body, version: head.version },
            })
          : api.POST(`${S}/charge-heads`, { params: { path }, body });
      }}
    >
      <Text name="name" label={m.charges.name} required maxLength={100} autoFocus defaultValue={head?.name ?? ""} />
      <Pick name="purpose" label={m.charges.purpose} options={m.charges.purposes} defaultValue={head?.purpose ?? "service"} />
      <Pick
        name="fund_id"
        label={m.charges.fund}
        options={Object.fromEntries(funds.map((fund) => [fund.id, fund.name]))}
        value={fundId}
        onChange={(event) => setFundId(event.target.value)}
      />
      {direct ? (
        <p className="quiet">{m.charges.direct}.</p>
      ) : (
        <Pick
          name="income_account_id"
          label={m.charges.income}
          options={{
            "": m.ledger.chooseAccount,
            ...Object.fromEntries(
              accounts
                .filter((one) => one.type === "income" && !one.heading && one.active)
                .map((one) => [one.id, `${one.code} ${one.name}`]),
            ),
          }}
          defaultValue={head?.income_account_id ?? ""}
        />
      )}
      <Text name="position" label={m.charges.position} type="number" min={0} max={1000} required defaultValue={position} />
      <label className="tick">
        <input type="checkbox" name="bears_interest" defaultChecked={head?.bears_interest ?? true} />
        {m.charges.bearsInterest}
      </label>
      <label className="tick">
        <input type="checkbox" name="counts_for_gst" defaultChecked={head?.counts_for_gst ?? true} />
        {m.charges.countsForGst}
      </label>
      {head && (
        <label className="tick">
          <input type="checkbox" name="active" defaultChecked={head.active} />
          {m.charges.active}
        </label>
      )}
    </FormDialog>
  );
}

function ReadingsDialog({ head, close }: { head: Head; close: () => void }) {
  const [starts_on, setStartsOn] = useState(`${today().slice(0, 7)}-01`);
  const params = { head_id: head.id };
  const query = useRead(["billing", "readings", head.id, starts_on], (api, path) =>
    api.GET(`${S}/charge-heads/{head_id}/readings`, { params: { path: { ...path, ...params }, query: { starts_on } } }),
  );
  return (
    <FormDialog
      title={m.charges.readingsTitle(head.name, spanName(starts_on))}
      close={close}
      send={(values) => (api, path) =>
        api.PUT(`${S}/charge-heads/{head_id}/readings`, {
          params: { path: { ...path, ...params } },
          body: {
            starts_on,
            readings: (query.data?.items ?? [])
              .map((one) => ({ unit_id: one.unit_id, quantity: required(values, one.unit_id).replace(/,/g, "") }))
              .filter((one) => one.quantity),
          },
        })
      }
    >
      <p>{m.charges.readingsHelp}</p>
      <Pick
        name="month"
        label={m.bills.month}
        options={monthOptions(today(), 11, 1)}
        value={starts_on}
        onChange={(event) => setStartsOn(event.target.value)}
      />
      {query.isPending && <Loading />}
      {query.isError && <Failure error={query.error} />}
      <div className="readings" key={starts_on}>
        {query.data?.items.map((one) => (
          <label key={one.unit_id}>
            <span>{one.flat}</span>
            <input
              name={one.unit_id}
              aria-label={m.charges.readingOf(one.flat)}
              inputMode="decimal"
              maxLength={15}
              defaultValue={one.quantity === null ? "" : plainPercent(one.quantity)}
            />
          </label>
        ))}
      </div>
    </FormDialog>
  );
}
