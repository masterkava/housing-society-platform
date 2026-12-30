import type { Schemas } from "@hsp/api-client";
import { formatDay, formatMoney, isNothing, today } from "@hsp/domain";
import { Badge, Button, Failure, Loading } from "@hsp/ui-web";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { S, useChange, useMay, usePages, useRead, useSocietyId } from "../../app/api";
import { entry, FormDialog, Pick, ReasonDialog, required, Text } from "../../app/form";
import { m } from "../../i18n";
import { typedAmount } from "../books/shared";
import { useHeads, useOnce } from "./shared";

type Adjustment = Schemas["AdjustmentView"];
type Detail = Schemas["ReceivableAccountDetail"];
type Due = Schemas["OpenItemView"];
type Kind = Adjustment["kind"];
type Cause = NonNullable<Adjustment["cause"]>;

const TONES = { submitted: "warn", approved: "warn", posted: "good", rejected: "bad", withdrawn: "plain" } as const;

export function CorrectionsPage() {
  return (
    <>
      <h1>{m.corrections.title}</h1>
      <p className="lead">{m.corrections.lead}</p>
      <List show="waiting" />
      <List show="all" />
    </>
  );
}

function List({ show }: { show: "waiting" | "all" }) {
  const waiting = show === "waiting";
  const query = usePages(["billing", "adjustments", show], (cursor) => (api, path) =>
    api.GET(`${S}/adjustments`, { params: { path, query: { show, limit: 30, ...(cursor ? { cursor } : {}) } } }),
  );
  if (query.isError) return <Failure error={query.error} />;
  if (!query.rows) return <Loading />;
  const rows = waiting ? query.rows : query.rows.filter((one) => one.status !== "submitted" && one.status !== "approved");
  return (
    <section className={`panel ${waiting && rows.length ? "next" : ""}`}>
      <h2>{waiting ? m.corrections.waiting : m.corrections.all}</h2>
      {rows.length === 0 && <p className="quiet">{waiting ? m.corrections.noneWaiting : m.corrections.none}</p>}
      {rows.map((one) => (
        <One key={one.id} row={one} />
      ))}
      {query.hasNextPage && (
        <Button busy={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
    </section>
  );
}

function One({ row }: { row: Adjustment }) {
  const societyId = useSocietyId();
  const [step, setStep] = useState<"agree" | "refuse" | null>(null);
  const mayPrepare = useMay("billing.adjustment.prepare");
  const mayApprove = useMay("billing.adjustment.approve");
  const maySecond = useMay("billing.adjustment.second");
  const params = { path: { society_id: societyId, adjustment_id: row.id } };
  const back = useChange<Adjustment>(() => (api) => api.POST(`${S}/adjustments/{adjustment_id}/withdraw`, { params }));
  const second = row.status === "approved";
  const waits = row.status === "submitted" || second;
  const mine = !row.prepared_by_me && !(second && row.decided_by_me) && (second ? maySecond : mayApprove) && waits;
  const title = m.corrections.kinds[row.kind];
  return (
    <article className="entry" aria-label={`${title}, ${row.flat ?? row.party_name}`}>
      <ul className="rows">
        <li>
          <span>
            <strong>{title}</strong>,{" "}
            <Link to="/s/$societyId/dues/$accountId" params={{ societyId, accountId: row.account_id }}>
              {[row.flat, row.party_name].filter(Boolean).join(", ")}
            </Link>
          </span>
          <strong>{formatMoney(row.total)}</strong>
          <span className="quiet">
            {row.cause && `${m.corrections.causes[row.cause]}. `}
            {row.reason}
          </span>
          <span className="quiet">
            {row.prepared_by_me ? m.corrections.askedByMe : m.corrections.asked(row.prepared_by)}, {formatDay(row.on)}
            {row.decided_by && row.status !== "rejected" && `. ${m.corrections.agreed(row.decided_by)}`}
            {row.seconded_by && row.status !== "rejected" && `. ${m.corrections.agreed(row.seconded_by)}`}
          </span>
        </li>
      </ul>
      {row.status === "rejected" && (
        <p>{m.corrections.refused(row.seconded_by ?? row.decided_by, row.decision_reason ?? "")}</p>
      )}
      <div className="row-actions">
        <Badge tone={TONES[row.status]}>{m.corrections.status[row.status]}</Badge>
        {row.note_id && (
          <Link to="/s/$societyId/notes/$noteId" params={{ societyId, noteId: row.note_id }}>
            {m.corrections.noteLink}
          </Link>
        )}
        {mine && (
          <>
            <Button look="main" onClick={() => setStep("agree")}>
              {m.corrections.approve}
            </Button>
            <Button onClick={() => setStep("refuse")}>{m.corrections.refuse}</Button>
          </>
        )}
        {waits && mayPrepare && (
          <Button busy={back.isPending} onClick={() => back.mutate()}>
            {m.corrections.takeBack}
          </Button>
        )}
      </div>
      {back.isError && <Failure error={back.error} />}
      {step === "agree" && (
        <FormDialog<Adjustment>
          title={m.corrections.approve}
          submit={m.corrections.approve}
          close={() => setStep(null)}
          send={() => (api) =>
            api.POST(`${S}/adjustments/{adjustment_id}/${second ? "second" : "approve"}`, { params })
          }
        >
          <p>
            <strong>
              {title}, {row.flat ?? row.party_name}, {formatMoney(row.total)}
            </strong>
          </p>
          <p>{row.reason}</p>
        </FormDialog>
      )}
      {step === "refuse" && (
        <ReasonDialog<Adjustment>
          title={m.corrections.refuse}
          submit={m.corrections.refuse}
          close={() => setStep(null)}
          send={(reason) => (api) =>
            api.POST(`${S}/adjustments/{adjustment_id}/${second ? "decline" : "reject"}`, { params, body: { reason } })
          }
        />
      )}
    </article>
  );
}

/** What can be corrected depends on what the member owes and on whether the flat was sold. */
export function CorrectionDialog({
  account,
  partName,
  close,
}: {
  account: Detail;
  partName: (part: Schemas["ComponentView"]) => string;
  close: () => void;
}) {
  const key = useOnce();
  const [kind, setKind] = useState<Kind>("credit_note");
  const [cause, setCause] = useState<Cause>("correction");
  // What is paid can be corrected too. The money is then kept as an advance.
  const query = useRead(["dues", account.id, "all"], (api, path) =>
    api.GET(`${S}/receivable-accounts/{account_id}`, {
      params: { path: { ...path, account_id: account.id }, query: { also_paid: true } },
    }),
  );
  const all = query.data?.open_items ?? account.open_items;
  // The old books say what is owed, not what it was charged for. That can only be written off.
  const dues = kind === "credit_note" ? all.filter((due) => due.source !== "opening") : all.filter((due) => !isNothing(due.unpaid));
  const [chosen, setItemId] = useState("");
  const itemId = dues.some((due) => due.id === chosen) ? chosen : (dues[0]?.id ?? "");
  const heads = useHeads().data?.items.filter((head) => head.active) ?? [];
  const kinds = Object.fromEntries(
    Object.entries(m.corrections.kinds).filter(([one]) => one !== "transfer" || account.closed_to_bills_on),
  );
  const item = dues.find((one) => one.id === itemId);
  const dueName = (due: Due) =>
    `${due.reference ?? m.dues.broughtOver}, ${m.dues.dueOn(formatDay(due.due_on))}, ${formatMoney(kind === "credit_note" ? due.total : due.unpaid)}`;
  const amounts = (values: FormData) =>
    [...values.entries()]
      .filter(([name]) => name.startsWith("part."))
      .map(([name, value]) => ({ component_id: name.slice(5), amount: typedAmount(String(value)) }))
      .filter((one) => one.amount !== "0");
  return (
    <FormDialog<Adjustment>
      title={m.corrections.askTitle(account.flat ?? account.party_name)}
      submit={m.corrections.send}
      wide
      close={close}
      send={(values) => (api, path) =>
        api.POST(`${S}/adjustments`, {
          params: { path, header: { "idempotency-key": key } },
          body: {
            kind,
            account_id: account.id,
            on: required(values, "on"),
            reason: required(values, "reason"),
            item_id: kind === "credit_note" ? itemId || null : null,
            cause: kind === "credit_note" ? cause : null,
            amounts: amounts(values),
            head_id: entry(values, "head_id"),
            amount: typedAmount(required(values, "amount")),
            due_on: entry(values, "due_on"),
            item_ids: values.getAll("item_ids").map(String),
          },
        })
      }
    >
      <Pick
        name="kind"
        label={m.corrections.what}
        help={m.corrections.kindHelp[kind]}
        options={kinds}
        value={kind}
        onChange={(event) => setKind(event.target.value as Kind)}
      />
      {kind === "credit_note" && (
        <Pick
          name="cause"
          label={m.corrections.cause}
          options={m.corrections.causes}
          value={cause}
          onChange={(event) => setCause(event.target.value as Cause)}
        />
      )}
      {(kind === "credit_note" || kind === "write_off") &&
        (dues.length === 0 ? (
          <p>{m.dues.nothing}</p>
        ) : (
          <Pick
            name="item_id"
            label={m.corrections.item}
            options={Object.fromEntries(dues.map((due) => [due.id, dueName(due)]))}
            value={itemId}
            onChange={(event) => setItemId(event.target.value)}
          />
        ))}
      {item && (kind === "write_off" || (kind === "credit_note" && cause !== "cancellation")) && (
        <PartAmounts key={`${kind}-${item.id}`} item={item} taxToo={kind === "write_off"} partName={partName} />
      )}
      {kind === "debit_note" && (
        <>
          <Pick
            name="head_id"
            label={m.corrections.charge}
            options={Object.fromEntries(heads.map((head) => [head.id, head.name]))}
          />
          <div className="pair">
            <Text name="amount" label={m.corrections.amount} inputMode="decimal" required maxLength={20} />
            <Text name="due_on" label={m.corrections.due} type="date" required />
          </div>
        </>
      )}
      {kind === "transfer" && (
        <fieldset>
          <legend>{m.corrections.items}</legend>
          {dues.map((due) => (
            <label className="tick" key={due.id}>
              <input type="checkbox" name="item_ids" value={due.id} defaultChecked />
              {dueName(due)}
            </label>
          ))}
        </fieldset>
      )}
      <Text name="on" label={m.corrections.on} type="date" required defaultValue={today()} />
      <Text name="reason" label={m.common.reason} required minLength={3} maxLength={500} />
    </FormDialog>
  );
}

function PartAmounts({
  item,
  taxToo,
  partName,
}: {
  item: Due;
  taxToo: boolean;
  partName: (part: Schemas["ComponentView"]) => string;
}) {
  return (
    <fieldset className="part-amounts">
      <legend>{m.corrections.howMuch}</legend>
      {item.components
        .filter((part) => (taxToo ? !isNothing(part.unpaid) : part.kind !== "tax"))
        .map((part) => (
          <Text
            key={part.id}
            name={`part.${part.id}`}
            label={m.corrections.amountOf(partName(part))}
            help={m.corrections.unpaidOf(formatMoney(part.unpaid), formatMoney(part.amount))}
            inputMode="decimal"
            maxLength={20}
          />
        ))}
    </fieldset>
  );
}
