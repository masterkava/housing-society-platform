import type { Schemas } from "@hsp/api-client";
import { formatDay, formatMoney, howCharged, isNothing, spanName, today } from "@hsp/domain";
import { Badge, Button, Dialog, Failure, Loading } from "@hsp/ui-web";
import { Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useState } from "react";

import { S, useChange, useMay, useRead, useSocietyId } from "../../app/api";
import { entry, FormDialog, Pick, ReasonDialog, required, Text } from "../../app/form";
import { m, words } from "../../i18n";
import { Facts, Figure } from "../books/shared";
import { monthOptions, useHeads } from "./shared";

type Run = Schemas["RunView"];
type Detail = Schemas["RunDetail"];
type Item = Schemas["RunItemView"];

const TONES = { draft: "plain", submitted: "warn", issuing: "blue", issued: "good", withdrawn: "plain" } as const;

const runName = (run: Run) =>
  (run.kind === "regular" ? m.bills.of : m.bills.extraOf)(spanName(run.starts_on, run.months));

export function BillsPage() {
  const societyId = useSocietyId();
  const mayPrepare = useMay("billing.run.prepare");
  const [preparing, setPreparing] = useState(false);
  const query = useRead(["billing", "runs"], (api, path) => api.GET(`${S}/bill-runs`, { params: { path } }));
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const runs = query.data.items;
  const open = runs.some((run) => run.status !== "issued");
  return (
    <>
      <div className="page-head">
        <h1>{m.bills.title}</h1>
        {mayPrepare && !open && (
          <Button look="main" onClick={() => setPreparing(true)}>
            {m.bills.prepare}
          </Button>
        )}
      </div>
      <p className="lead">{m.bills.lead}</p>
      {runs.length === 0 ? (
        <div className="empty">
          <h2>{m.bills.empty}</h2>
          <p>{m.bills.emptyHelp}</p>
          <Link className="button plain" to="/s/$societyId/charges" params={{ societyId }}>
            {m.billingNav.charges}
          </Link>
        </div>
      ) : (
        <ul className="choices">
          {runs.map((run) => (
            <li key={run.id}>
              <Link to="/s/$societyId/bills/runs/$runId" params={{ societyId, runId: run.id }}>
                <span>
                  <strong>{runName(run)}</strong>
                  <span className="quiet under">
                    {m.bills.count(run.bills)}, {formatMoney(run.status === "issued" ? run.issued_total : run.total)}
                  </span>
                </span>
                <Badge tone={TONES[run.status]}>{m.bills.status[run.status]}</Badge>
              </Link>
            </li>
          ))}
        </ul>
      )}
      {preparing && <PrepareDialog close={() => setPreparing(false)} />}
    </>
  );
}

function HeadTicks({ chosen }: { chosen: string[] }) {
  const heads = useHeads().data?.items.filter((head) => head.active) ?? [];
  return (
    <fieldset>
      <legend>{m.bills.which}</legend>
      <p className="quiet">{m.bills.whichHelp}</p>
      {heads.map((head) => (
        <label className="tick" key={head.id}>
          <input type="checkbox" name="head_ids" value={head.id} defaultChecked={chosen.includes(head.id)} />
          {head.name}
        </label>
      ))}
    </fieldset>
  );
}

function PrepareDialog({ close }: { close: () => void }) {
  const societyId = useSocietyId();
  const navigate = useNavigate();
  const [kind, setKind] = useState<Run["kind"]>("regular");
  const now = today();
  return (
    <FormDialog<Detail>
      title={m.bills.prepare}
      submit={m.bills.prepare}
      close={close}
      send={(values) => (api, path) =>
        api.POST(`${S}/bill-runs`, {
          params: { path },
          body: {
            kind,
            starts_on: required(values, "starts_on"),
            bill_date: required(values, "bill_date"),
            due_on: entry(values, "due_on"),
            head_ids: values.getAll("head_ids").map(String),
            left_out: [],
            reason: entry(values, "reason"),
          },
        })
      }
      done={(run) => void navigate({ to: "/s/$societyId/bills/runs/$runId", params: { societyId, runId: run.id } })}
    >
      <p>{m.bills.prepareHelp}</p>
      <Pick
        name="kind"
        label={m.bills.kind}
        options={m.bills.kinds}
        value={kind}
        onChange={(event) => setKind(event.target.value as Run["kind"])}
      />
      <Pick
        name="starts_on"
        label={m.bills.month}
        help={m.bills.monthCovers}
        options={monthOptions(now, 11, 3)}
        defaultValue={`${now.slice(0, 7)}-01`}
      />
      <div className="pair">
        <Text name="bill_date" label={m.bills.billDate} type="date" required defaultValue={now} />
        <Text name="due_on" label={m.bills.dueOn} help={m.bills.dueHelp} type="date" />
      </div>
      {kind === "supplementary" && (
        <>
          <HeadTicks chosen={[]} />
          <Text name="reason" label={m.common.reason} required minLength={3} maxLength={500} />
        </>
      )}
    </FormDialog>
  );
}

export function RunPage({ runId }: { runId: string }) {
  const societyId = useSocietyId();
  const mayPrepare = useMay("billing.run.prepare");
  const mayApprove = useMay("billing.run.approve");
  const [step, setStep] = useState<"change" | "approve" | "reject" | null>(null);
  const [shown, setShown] = useState<Item | null>(null);
  const query = useRead(["billing", "run", runId], (api, path) =>
    api.GET(`${S}/bill-runs/{run_id}`, { params: { path: { ...path, run_id: runId } } }),
  );
  const params = { path: { society_id: societyId, run_id: runId } };
  const move = useChange<Detail, "submit" | "withdraw" | "continue">(
    (what) => (api) => api.POST(`${S}/bill-runs/{run_id}/${what}`, { params }),
  );
  const change = useChange<Detail, Partial<Schemas["RunUpdate"]>>((part) => (api) => {
    const { version, bill_date, due_on, head_ids, left_out, reason } = query.data!;
    return api.PUT(`${S}/bill-runs/{run_id}`, {
      params,
      body: { version, bill_date, due_on, head_ids, left_out, reason, ...part },
    });
  });
  const making = query.data?.status === "issuing" && !query.data.problem;
  const { refetch } = query;
  useEffect(() => {
    if (!making) return;
    const timer = setInterval(() => void refetch(), 2000);
    return () => clearInterval(timer);
  }, [making, refetch]);
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const run = query.data;
  const draft = run.status === "draft";
  const busy = move.isPending || change.isPending;
  const figures: [string, string][] = [
    [m.bills.billsLabel, String(run.bills)],
    [m.bills.charges, formatMoney(run.charges)],
    ...(isNothing(run.interest) ? [] : [[m.bills.interest, formatMoney(run.interest)] as [string, string]]),
    ...(isNothing(run.tax) ? [] : [[m.bills.tax, formatMoney(run.tax)] as [string, string]]),
    [m.bills.total, formatMoney(run.total)],
  ];
  return (
    <>
      <Link to="/s/$societyId/bills" params={{ societyId }} className="back">
        {m.bills.title}
      </Link>
      <div className="page-head">
        <h1>{runName(run)}</h1>
        <Badge tone={TONES[run.status]}>{m.bills.status[run.status]}</Badge>
      </div>
      {draft && run.decision_reason && (
        <p className="notice warn">{m.bills.sentBack(run.decided_by, run.decision_reason)}</p>
      )}
      <dl className="figures of-money">
        {figures.map(([name, value]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      <section className="panel">
        <Facts
          items={[
            [m.bills.billDate, formatDay(run.bill_date)],
            [m.bills.dueOn, formatDay(run.due_on)],
            [m.common.reason, run.reason],
          ]}
        />
        <p className="quiet spaced">
          {run.prepared_by_me ? m.bills.preparedByMe : m.bills.prepared(run.prepared_by)}
          {(run.status === "issuing" || run.status === "issued") && `. ${m.bills.approved(run.decided_by)}`}.
        </p>
      </section>
      {draft && run.problems > 0 && (
        <div className="notice warn">
          <p>{m.bills.wrong(run.problems)}</p>
        </div>
      )}
      {run.status === "issuing" && !run.problem && (
        <p className="notice good" role="status">
          {m.bills.making(run.issued, run.bills)}
        </p>
      )}
      {run.status === "issuing" && run.problem && (
        <div className="notice bad" role="alert">
          <p>{m.bills.stopped}</p>
          <p>{words.errors[run.problem] ?? words.errors.unknown}</p>
          {mayApprove && (
            <Button busy={busy} onClick={() => move.mutate("continue")}>
              {m.bills.goOn}
            </Button>
          )}
        </div>
      )}
      {(move.error ?? change.error) && <Failure error={(move.error ?? change.error)!} />}
      <div className="actions above">
        {run.status === "submitted" && mayApprove && !run.prepared_by_me && (
          <>
            <Button look="main" onClick={() => setStep("approve")}>
              {m.bills.approve}
            </Button>
            <Button onClick={() => setStep("reject")}>{m.bills.reject}</Button>
          </>
        )}
        {draft && mayPrepare && (
          <>
            <Button look="main" busy={busy} disabled={run.problems > 0} onClick={() => move.mutate("submit")}>
              {m.bills.handIn}
            </Button>
            <Button busy={busy} onClick={() => setStep("change")}>
              {m.common.change}
            </Button>
            <Button busy={busy} onClick={() => change.mutate({})}>
              {m.bills.workOut}
            </Button>
            <Button busy={busy} onClick={() => move.mutate("withdraw")}>
              {m.bills.drop}
            </Button>
          </>
        )}
        {run.status === "submitted" && mayPrepare && (
          <Button busy={busy} onClick={() => move.mutate("withdraw")}>
            {m.bills.takeBack}
          </Button>
        )}
      </div>
      {run.status === "submitted" && mayApprove && run.prepared_by_me && <p className="quiet">{m.bills.needsOther}</p>}
      <Items
        run={run}
        show={setShown}
        busy={busy}
        {...(draft && mayPrepare
          ? {
              leaveOut: (unitId: string, out: boolean) =>
                change.mutate({
                  left_out: out ? [...run.left_out, unitId] : run.left_out.filter((one) => one !== unitId),
                }),
            }
          : {})}
      />
      {shown && <HowDialog item={shown} close={() => setShown(null)} />}
      {step === "approve" && (
        <FormDialog<Detail>
          title={m.bills.approve}
          submit={m.bills.approve}
          close={() => setStep(null)}
          send={() => (api) => api.POST(`${S}/bill-runs/{run_id}/approve`, { params })}
        >
          <p>
            <strong>
              {m.bills.count(run.bills)}, {formatMoney(run.total)}
            </strong>
          </p>
          <p>{m.bills.approveHelp}</p>
        </FormDialog>
      )}
      {step === "reject" && (
        <ReasonDialog
          title={m.bills.reject}
          submit={m.bills.reject}
          help={m.bills.rejectHelp}
          close={() => setStep(null)}
          send={(reason) => (api) => api.POST(`${S}/bill-runs/{run_id}/reject`, { params, body: { reason } })}
        />
      )}
      {step === "change" && (
        <FormDialog<Detail>
          title={m.common.change}
          close={() => setStep(null)}
          send={(values) => (api) =>
            api.PUT(`${S}/bill-runs/{run_id}`, {
              params,
              body: {
                version: run.version,
                bill_date: required(values, "bill_date"),
                due_on: entry(values, "due_on"),
                head_ids: values.getAll("head_ids").map(String),
                left_out: run.left_out,
                reason: entry(values, "reason"),
              },
            })
          }
        >
          <div className="pair">
            <Text name="bill_date" label={m.bills.billDate} type="date" required defaultValue={run.bill_date} />
            <Text name="due_on" label={m.bills.dueOn} help={m.bills.dueHelp} type="date" defaultValue={run.due_on} />
          </div>
          <HeadTicks chosen={run.head_ids} />
          {run.kind === "supplementary" && (
            <Text name="reason" label={m.common.reason} required minLength={3} maxLength={500} defaultValue={run.reason ?? ""} />
          )}
        </FormDialog>
      )}
    </>
  );
}

function Items(props: {
  run: Detail;
  show: (item: Item) => void;
  busy: boolean;
  leaveOut?: (unitId: string, out: boolean) => void;
}) {
  const societyId = useSocietyId();
  const { run, leaveOut } = props;
  const interest = !isNothing(run.interest);
  const tax = !isNothing(run.tax);
  return (
    <div className="scroll">
      <table className="figures-table">
        <caption>{m.bills.flats}</caption>
        <thead>
          <tr>
            <th scope="col">{m.bills.flat}</th>
            <th scope="col">{m.bills.owner}</th>
            <th scope="col" className="figure">
              {m.bills.last}
            </th>
            <th scope="col" className="figure">
              {m.bills.charges}
            </th>
            {interest && (
              <th scope="col" className="figure">
                {m.bills.interest}
              </th>
            )}
            {tax && (
              <th scope="col" className="figure">
                {m.bills.tax}
              </th>
            )}
            <th scope="col" className="figure">
              {m.bills.total}
            </th>
            {leaveOut && <th scope="col">{m.bills.leaveOut}</th>}
          </tr>
        </thead>
        <tbody>
          {run.items.map((item) => (
            <tr key={item.unit_id} className={item.left_out ? "past" : ""}>
              <th scope="row">
                {item.invoice_id ? (
                  <Link to="/s/$societyId/bills/$invoiceId" params={{ societyId, invoiceId: item.invoice_id }}>
                    {item.flat}
                  </Link>
                ) : (
                  <button
                    type="button"
                    className="as-link"
                    aria-label={m.bills.explain(item.flat)}
                    onClick={() => props.show(item)}
                  >
                    {item.flat}
                  </button>
                )}
              </th>
              <td>
                {item.party_name}
                {!item.left_out &&
                  item.problems.map((one) => (
                    <span className="field-error under" key={`${one.code}-${one.charge}`}>
                      {m.bills.about(m.bills.problem[one.code] ?? words.fields.other!, one.charge)}
                    </span>
                  ))}
              </td>
              {item.previous === null ? <td /> : <Figure of={item.previous} />}
              <Figure of={item.charges} />
              {interest && <Figure of={item.interest} blank />}
              {tax && <Figure of={item.tax} blank />}
              <Figure of={item.total} />
              {leaveOut && (
                <td>
                  <input
                    type="checkbox"
                    aria-label={m.bills.leaveOutFlat(item.flat)}
                    checked={item.left_out}
                    disabled={props.busy}
                    onChange={(event) => leaveOut(item.unit_id, event.target.checked)}
                  />
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function HowDialog({ item, close }: { item: Item; close: () => void }) {
  return (
    <Dialog title={m.bills.how(item.flat)} close={close}>
      <ul className="rows">
        {item.lines.map((line) => (
          <li key={line.name}>
            <span>{line.name}</span>
            <strong>{formatMoney(line.amount)}</strong>
            <span className="quiet">{howCharged(line.inputs)}</span>
          </li>
        ))}
        {!isNothing(item.interest) && (
          <li>
            <span>{m.bills.interest}</span>
            <strong>{formatMoney(item.interest)}</strong>
          </li>
        )}
        {!isNothing(item.tax) && (
          <li>
            <span>{m.bills.tax}</span>
            <strong>{formatMoney(item.tax)}</strong>
          </li>
        )}
      </ul>
      <div className="actions">
        <Button onClick={close}>{m.common.close}</Button>
      </div>
    </Dialog>
  );
}
