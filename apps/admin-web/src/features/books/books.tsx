import type { Schemas } from "@hsp/api-client";
import { formatDay, formatInstant, formatMoney, today } from "@hsp/domain";
import { Badge, Button, Failure, Loading } from "@hsp/ui-web";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { S, useChange, useMay, useRead, useSocietyId } from "../../app/api";
import { FormDialog, Pick, ReasonDialog, required, Text } from "../../app/form";
import { m } from "../../i18n";
import { type Period, periodName, useOpening, useYears, type Year, yearOf } from "./shared";

type Request = Schemas["CloseRequestView"];

const TONES = { future: "plain", open: "good", soft_closed: "warn", closed: "blue" } as const;

export function BooksPage() {
  const years = useYears();
  const mayStart = useMay("accounting.chart.manage");
  const readsJournal = useMay("accounting.journal.read");
  const [starting, setStarting] = useState(false);
  if (years.isPending) return <Loading />;
  if (years.isError) return <Failure error={years.error} retry={() => void years.refetch()} />;
  const { items, requests } = years.data;
  if (items.length === 0)
    return (
      <>
        <h1>{m.books.title}</h1>
        <div className="empty">
          <h2>{m.books.notStarted}</h2>
          <p>{mayStart ? m.books.startHelp : m.books.notStartedHelp}</p>
          {mayStart && (
            <Button look="main" onClick={() => setStarting(true)}>
              {m.books.start}
            </Button>
          )}
        </div>
        {starting && (
          <FormDialog
            title={m.books.start}
            submit={m.books.start}
            close={() => setStarting(false)}
            send={(values) => (api, path) =>
              api.POST(`${S}/books`, {
                params: { path },
                body: {
                  chart: required(values, "chart") as "cooperative" | "association",
                  from_month: required(values, "from_month"),
                },
              })
            }
          >
            <Pick name="chart" label={m.books.chart} options={m.books.charts} />
            <Text
              name="from_month"
              label={m.books.fromMonth}
              help={m.books.fromMonthHelp}
              type="date"
              required
              defaultValue={`${today().slice(0, 7)}-01`}
            />
          </FormDialog>
        )}
      </>
    );
  const open = requests.filter((request) => request.status === "proposed");
  return (
    <>
      <h1>{m.books.title}</h1>
      <Figures year={yearOf(items, today())!} />
      {open.length > 0 && <Requests years={items} requests={open} />}
      {items.map((year) => (
        <YearPanel key={year.id} year={year} requests={open} newest={year === items[0]} />
      ))}
      <div className="columns">
        <Checks />
        {readsJournal && <OpeningPanel />}
      </div>
      <Decided years={items} requests={requests.filter((request) => request.status !== "proposed")} />
    </>
  );
}

function Figures({ year }: { year: Year }) {
  const societyId = useSocietyId();
  const until = today() < year.ends_on ? today() : year.ends_on;
  const query = { since: year.starts_on, until: until < year.starts_on ? year.starts_on : until };
  const mayRead = useMay("accounting.journal.read");
  const money = useRead(
    ["books", "money", query],
    (api, path) => api.GET(`${S}/reports/receipts-payments`, { params: { path, query } }),
    mayRead,
  );
  const income = useRead(
    ["books", "income", query],
    (api, path) => api.GET(`${S}/reports/income-expenditure`, { params: { path, query } }),
    mayRead,
  );
  const dues = useRead(
    ["dues"],
    (api, path) => api.GET(`${S}/receivable-accounts`, { params: { path } }),
    useMay("billing.account.read"),
  );
  return (
    <dl className="figures of-money">
      {money.data && (
        <div>
          <dt>{m.books.inBank}</dt>
          <dd>{formatMoney(money.data.closing)}</dd>
        </div>
      )}
      {dues.data && (
        <div>
          <dt>
            <Link to="/s/$societyId/dues" params={{ societyId }}>
              {m.books.owed}
            </Link>
          </dt>
          <dd>{formatMoney(dues.data.owed)}</dd>
        </div>
      )}
      {income.data && (
        <div>
          <dt>{m.books.surplus}</dt>
          <dd>{formatMoney(income.data.surplus.amount)}</dd>
        </div>
      )}
    </dl>
  );
}

const find = (years: Year[], id: string) => years.flatMap((year) => year.periods).find((period) => period.id === id);

const titleOf = (years: Year[], request: Request) => {
  const period = find(years, request.period_id);
  const year = years.find((one) => one.id === request.year_id);
  if (request.kind === "close_year") return m.books.request(m.closeKind.close_year, year?.label ?? "");
  return m.books.request(m.closeKind[request.kind], period ? periodName(period) : "");
};

function Requests({ years, requests }: { years: Year[]; requests: Request[] }) {
  const mayClose = useMay("accounting.period.close");
  const mayConfirm = useMay("accounting.period.confirm");
  const [step, setStep] = useState<{ request: Request; what: "approve" | "reject" } | null>(null);
  const takeBack = useChange<unknown, string>((request_id) => (api, path) =>
    api.POST(`${S}/close-requests/{request_id}/withdraw`, { params: { path: { ...path, request_id } } }),
  );
  return (
    <section className="panel next">
      <h2>{m.books.requests}</h2>
      {takeBack.isError && <Failure error={takeBack.error} />}
      <ul className="rows">
        {requests.map((request) => (
          <li key={request.id}>
            <strong>{titleOf(years, request)}</strong>
            <span className="row-actions">
              {request.requested_by_me ? (
                <Button busy={takeBack.isPending} onClick={() => takeBack.mutate(request.id)}>
                  {m.books.takeBack}
                </Button>
              ) : (
                (request.kind === "reopen_period" ? mayConfirm : mayClose) && (
                  <>
                    <Button look="main" onClick={() => setStep({ request, what: "approve" })}>
                      {m.books.approve}
                    </Button>
                    <Button onClick={() => setStep({ request, what: "reject" })}>{m.books.reject}</Button>
                  </>
                )
              )}
            </span>
            <span className="quiet">
              {m.books.asked(request.requested_by)}, {formatInstant(request.requested_at)}. {request.reason}
            </span>
          </li>
        ))}
      </ul>
      {step && (
        <ReasonDialog
          title={titleOf(years, step.request)}
          submit={m.books[step.what]}
          {...(step.request.kind === "close_year" && step.what === "approve" ? { help: m.books.askYearHelp } : {})}
          close={() => setStep(null)}
          send={(reason) => (api, path) =>
            api.POST(`${S}/close-requests/{request_id}/${step.what}`, {
              params: { path: { ...path, request_id: step.request.id } },
              body: { reason },
            })
          }
        >
          {step.what === "approve" && step.request.kind !== "reopen_period" && (
            <Readiness periodId={step.request.period_id} />
          )}
        </ReasonDialog>
      )}
    </section>
  );
}

type Asking = { period: Period; what: "close" | "reopen" };

function YearPanel({ year, requests, newest }: { year: Year; requests: Request[]; newest: boolean }) {
  const mayPrepare = useMay("accounting.period.prepare");
  const mayClose = useMay("accounting.period.close");
  const [asking, setAsking] = useState<Asking | null>(null);
  const move = useChange<unknown, { period_id: string; step: "open" | "soft-close" | "resume" }>(
    ({ period_id, step }) =>
      (api, path) =>
        api.POST(`${S}/accounting-periods/{period_id}/${step}`, { params: { path: { ...path, period_id } } }),
  );
  const next = useChange((_: void) => (api, path) => api.POST(`${S}/financial-years`, { params: { path } }));
  // Months open and close one after the other, so only the first one of each kind offers the step.
  const toOpen = year.periods.find((period) => period.status === "future");
  const toClose = year.periods.find((period) => period.status !== "closed");
  const allClosed = year.periods.every((period) => period.kind === "adjustment" || period.status === "closed");
  const steps = (period: Period) => {
    if (requests.some((request) => request.period_id === period.id)) return <span>{m.books.waiting}</span>;
    const button = (text: string, act: () => void) => (
      <button type="button" className="as-link" aria-label={`${text}: ${periodName(period)}`} onClick={act}>
        {text}
      </button>
    );
    const go = (step: "open" | "soft-close" | "resume") => () => move.mutate({ period_id: period.id, step });
    return (
      <>
        {mayPrepare &&
          period === toOpen &&
          (period.kind === "month" || allClosed) &&
          button(m.books.open, go("open"))}
        {mayPrepare && period.status === "open" && period.kind === "month" && button(m.books.soft, go("soft-close"))}
        {mayClose && period.status === "soft_closed" && button(m.books.resume, go("resume"))}
        {mayPrepare &&
          period === toClose &&
          period.status !== "future" &&
          button(m.books.askClose, () => setAsking({ period, what: "close" }))}
        {mayClose &&
          period.status === "closed" &&
          year.status === "open" &&
          button(m.books.askReopen, () => setAsking({ period, what: "reopen" }))}
      </>
    );
  };
  return (
    <section className="panel">
      <div className="page-head">
        <h2>{m.books.year(year.label)}</h2>
        {newest && mayPrepare && (
          <Button busy={next.isPending} onClick={() => next.mutate()}>
            {m.books.nextYear}
          </Button>
        )}
      </div>
      {year.status === "closed" && <p>{m.books.yearClosed}</p>}
      {move.isError && <Failure error={move.error} />}
      {next.isError && <Failure error={next.error} />}
      <ul className="months">
        {year.periods.map((period) => (
          <li key={period.id} className={period.status}>
            <strong>{periodName(period)}</strong>
            <Badge tone={TONES[period.status]}>{m.periodStatus[period.status]}</Badge>
            <span className="row-actions">{steps(period)}</span>
            {period.kind === "adjustment" && period.status === "future" && (
              <span className="quiet">{m.books.adjustmentsHelp}</span>
            )}
          </li>
        ))}
      </ul>
      {asking && <AskDialog asking={asking} close={() => setAsking(null)} />}
    </section>
  );
}

function AskDialog({ asking: { period, what }, close }: { asking: Asking; close: () => void }) {
  const closing = what === "close";
  return (
    <ReasonDialog
      title={(closing ? m.books.askCloseTitle : m.books.askReopenTitle)(periodName(period))}
      submit={closing ? m.books.askClose : m.books.askReopen}
      help={
        !closing ? m.books.askReopenHelp : period.kind === "adjustment" ? m.books.askYearHelp : m.books.askCloseHelp
      }
      close={close}
      send={(reason) => (api, path) =>
        api.POST(`${S}/accounting-periods/{period_id}/request-${what}`, {
          params: { path: { ...path, period_id: period.id } },
          body: { reason },
        })
      }
    >
      {closing && <Readiness periodId={period.id} />}
    </ReasonDialog>
  );
}

function Readiness({ periodId }: { periodId: string }) {
  const query = useRead(["books", "readiness", periodId], (api, path) =>
    api.GET(`${S}/accounting-periods/{period_id}/readiness`, { params: { path: { ...path, period_id: periodId } } }),
  );
  if (!query.data) return query.isError ? <Failure error={query.error} /> : <Loading />;
  const { checks, notes, waiting_vouchers, unidentified } = query.data;
  const open = notes.filter((note) => !note.ok);
  const failed = checks.filter((check) => !check.ok);
  return (
    <div className={`notice ${failed.length ? "bad" : waiting_vouchers || unidentified || open.length ? "warn" : "good"}`}>
      {failed.length === 0 && <p>{m.books.ready}</p>}
      {failed.map((check) => (
        <p key={check.key}>
          {m.books.wrong}: {m.books.check[check.key] ?? check.key}
        </p>
      ))}
      {open.map((note) => (
        <p key={note.key}>{m.books.bankOpen(note.detail ?? "")}</p>
      ))}
      {waiting_vouchers > 0 && <p>{m.books.vouchersLeft(waiting_vouchers)}</p>}
      {unidentified && <p>{m.books.unidentified(formatMoney(unidentified))}</p>}
    </div>
  );
}

function Checks() {
  const query = useRead(["books", "check"], (api, path) => api.GET(`${S}/ledger-check`, { params: { path } }));
  return (
    <section className="panel">
      <h2>{m.books.checks}</h2>
      <p className="quiet">{m.books.checksHelp}</p>
      {query.isPending && <Loading />}
      {query.isError && <Failure error={query.error} />}
      <ul className="rows">
        {query.data?.items.map((check) => (
          <li key={check.key}>
            <span>{m.books.check[check.key] ?? check.key}</span>
            <Badge tone={check.ok ? "good" : "bad"}>{check.ok ? m.books.right : m.books.wrong}</Badge>
            {check.detail && <span className="quiet">{check.detail}</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}

function OpeningPanel() {
  const societyId = useSocietyId();
  const query = useOpening();
  if (!query.data) return null;
  const { opening } = query.data;
  return (
    <section className="panel">
      <h2>{m.books.opening}</h2>
      <p>{opening ? m.books.openingState[opening.status] : m.books.openingNone}</p>
      {opening && <p className="quiet">{formatDay(opening.on)}</p>}
      <Link to="/s/$societyId/books/opening" params={{ societyId }}>
        {m.books.openingLook}
      </Link>
    </section>
  );
}

function Decided({ years, requests }: { years: Year[]; requests: Request[] }) {
  if (requests.length === 0) return null;
  return (
    <details>
      <summary>{m.books.decided}</summary>
      <ul className="activity">
        {requests.map((request) => (
          <li key={request.id}>
            <div>
              <strong>{titleOf(years, request)}</strong>
              <span>
                {m.books.status[request.status]} {request.decided_by && m.ledger.by(request.decided_by)}
              </span>
            </div>
            <p className="quiet">
              {m.books.asked(request.requested_by)}: {request.reason}
            </p>
            {request.decision_reason && <p className="quiet">{request.decision_reason}</p>}
          </li>
        ))}
      </ul>
    </details>
  );
}
