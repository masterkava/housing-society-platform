import type { Schemas } from "@hsp/api-client";
import { formatInstant, today } from "@hsp/domain";
import { Badge, Button, Dialog, Failure, Loading } from "@hsp/ui-web";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { S, useMay, usePages, useRead, useSocietyId } from "../app/api";
import { FormDialog, Pick, required, Text } from "../app/form";
import { m } from "../i18n";
import { type Flat, UnitPicker } from "./unit-picker";

type Visit = Schemas["LogEntryView"];
type Gate = Schemas["GateView"];
type Incident = Schemas["IncidentView"];
type Show = keyof typeof m.visitorLog.show;

const TONES = {
  waiting: "warn", unanswered: "warn", approved: "good", keep_parcel: "blue", refused: "bad", at_gate: "blue",
  inside: "good", left: "plain", collected: "plain", gone: "plain",
} as const; // prettier-ignore

export const visitorSearch = (search: Record<string, unknown>): { show?: Show } =>
  typeof search.show === "string" && search.show !== "all" && search.show in m.visitorLog.show
    ? { show: search.show as Show }
    : {};

const called = (visit: Visit) =>
  visit.visitor_name && visit.company
    ? m.visitorLog.from(visit.visitor_name, visit.company)
    : (visit.visitor_name ?? visit.company ?? m.visitKind[visit.kind]);

export function VisitorsPage({ show = "all" }: { show?: Show | undefined }) {
  const societyId = useSocietyId();
  const [flat, setFlat] = useState<Flat | null>(null);
  const [picking, setPicking] = useState(false);
  const [day, setDay] = useState("");
  const query = usePages(["visits", show, flat?.id, day], (cursor) => (api, path) =>
    api.GET(`${S}/visits`, {
      params: {
        path,
        query: { show, limit: 50, ...(flat ? { unit_id: flat.id } : {}), ...(day ? { day } : {}), ...(cursor ? { cursor } : {}) },
      },
    }),
  );
  const { rows } = query;
  return (
    <>
      <div className="page-head">
        <div>
          <h1>{m.visitorLog.title}</h1>
          <p className="quiet">{m.visitorLog.lead}</p>
        </div>
      </div>
      <nav className="tabs" aria-label={m.visitorLog.title}>
        {(Object.keys(m.visitorLog.show) as Show[]).map((one) => (
          <Link
            key={one}
            to="/s/$societyId/visitors"
            params={{ societyId }}
            search={one === "all" ? {} : { show: one }}
            className="tab"
            activeOptions={{ exact: true, includeSearch: true }}
            aria-current={one === show ? "page" : undefined}
          >
            {m.visitorLog.show[one]}
          </Link>
        ))}
      </nav>
      {m.visitorLog.help[show] && <p className="quiet">{m.visitorLog.help[show]}</p>}
      <div className="range">
        <div className="field">
          <label htmlFor="visit-day">{m.visitorLog.day}</label>
          <input id="visit-day" type="date" value={day} max={today()} onChange={(event) => setDay(event.target.value)} />
        </div>
        <Button onClick={() => setPicking(true)}>{flat ? flat.label : m.visitorLog.pick}</Button>
        {flat && <Button onClick={() => setFlat(null)}>{m.visitorLog.anyFlat}</Button>}
      </div>
      {query.isError && <Failure error={query.error} retry={() => void query.refetch()} />}
      {query.isPending && <Loading />}
      {rows?.length === 0 && (
        <div className="empty">
          <h2>{m.visitorLog.none}</h2>
          <p>{m.visitorLog.noneHelp}</p>
        </div>
      )}
      {rows && rows.length > 0 && (
        <div className="scroll">
          <table className="figures-table">
            <thead>
              <tr>
                <th scope="col">{m.visitorLog.visitor}</th>
                <th scope="col">{m.visitorLog.flat}</th>
                <th scope="col">{m.visitorLog.came}</th>
                <th scope="col">{m.visitorLog.went}</th>
                <th scope="col">{m.visitorLog.how}</th>
                <th scope="col">{m.visitorLog.state}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((visit) => (
                <tr key={visit.id}>
                  <th scope="row">
                    {called(visit)}
                    <span className="quiet under">
                      {[m.visitKind[visit.kind], m.visitorLog.people(visit.people_count), visit.vehicle_number]
                        .filter(Boolean)
                        .join(", ")}
                    </span>
                  </th>
                  <td className="nowrap">{visit.unit_label ?? m.visitorLog.society}</td>
                  <td>
                    <span className="nowrap">{formatInstant(visit.arrived_at)}</span>
                    <span className="quiet under">
                      {[visit.gate, visit.recorded_by && m.visitorLog.guard(visit.recorded_by)].filter(Boolean).join(". ")}
                    </span>
                  </td>
                  <td className="nowrap">{visit.ended_at && formatInstant(visit.ended_at)}</td>
                  <td>
                    {visit.basis && m.entryBasis[visit.basis]}
                    <span className="quiet under">
                      {visit.reason ?? (visit.answered_by && m.visitorLog.by(visit.answered_by))}
                    </span>
                  </td>
                  <td>
                    <Badge tone={TONES[visit.status]}>{m.visitStatus[visit.status]}</Badge>
                  </td>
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
      {picking && (
        <Dialog title={m.visitorLog.pick} close={() => setPicking(false)}>
          <UnitPicker
            name="unit_id"
            value={null}
            choose={(chosen) => {
              setFlat(chosen);
              setPicking(false);
            }}
          />
          <div className="actions">
            <Button onClick={() => setPicking(false)}>{m.common.cancel}</Button>
          </div>
        </Dialog>
      )}
    </>
  );
}

export function GatePage() {
  const manages = useMay("visitors.gate.manage");
  const reads = useMay("visitors.incident.read");
  return (
    <>
      <h1>{m.gatePage.title}</h1>
      {reads && <Incidents />}
      {manages && <Setup />}
    </>
  );
}

function Setup() {
  const [step, setStep] = useState<"rule" | "add" | Gate | null>(null);
  const query = useRead(["gate-settings"], (api, path) => api.GET(`${S}/gate-settings`, { params: { path } }));
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const { gates, no_answer, answer_minutes, version } = query.data;
  const close = () => setStep(null);
  return (
    <>
      <section className="panel">
        <div className="page-head">
          <h2>{m.gatePage.rule}</h2>
          <Button onClick={() => setStep("rule")} aria-label={`${m.common.change}: ${m.gatePage.rule}`}>
            {m.common.change}
          </Button>
        </div>
        <p>
          {m.gatePage.wait(answer_minutes)} {m.gatePage.noAnswer[no_answer]}.
        </p>
        <p className="quiet">
          {m.gatePage.ruleHelp} {m.gatePage.noApp}
        </p>
      </section>
      <section className="panel">
        <div className="page-head">
          <h2>{m.gatePage.gates}</h2>
          <Button onClick={() => setStep("add")}>{m.gatePage.add}</Button>
        </div>
        {gates.length === 0 && <p className="quiet">{m.gatePage.none}</p>}
        <ul className="parts">
          {gates.map((gate) => (
            <li key={gate.id}>
              <span>
                {gate.name} {!gate.in_use && <Badge tone="plain">{m.gatePage.notInUse}</Badge>}
              </span>
              <button
                type="button"
                className="as-link"
                aria-label={m.gatePage.changeOne(gate.name)}
                onClick={() => setStep(gate)}
              >
                {m.gatePage.change}
              </button>
            </li>
          ))}
        </ul>
      </section>
      {step === "rule" && (
        <FormDialog
          title={m.gatePage.rule}
          close={close}
          send={(values) => (api, path) =>
            api.PUT(`${S}/gate-settings`, {
              params: { path },
              body: {
                version,
                no_answer: required(values, "no_answer") as Schemas["NoAnswer"],
                answer_minutes: Number(values.get("answer_minutes")),
              },
            })
          }
        >
          <p>{m.gatePage.ruleHelp}</p>
          <Text
            name="answer_minutes"
            label={m.gatePage.minutes}
            type="number"
            min={1}
            max={15}
            required
            defaultValue={answer_minutes}
          />
          <Pick
            name="no_answer"
            label={m.gatePage.what}
            help={m.gatePage.noApp}
            options={m.gatePage.noAnswer}
            defaultValue={no_answer}
          />
        </FormDialog>
      )}
      {step === "add" && (
        <FormDialog
          title={m.gatePage.add}
          submit={m.common.add}
          close={close}
          send={(values) => (api, path) =>
            api.POST(`${S}/gates`, { params: { path }, body: { name: required(values, "name") } })
          }
        >
          <Text name="name" label={m.gatePage.name} help={m.gatePage.nameHelp} required maxLength={60} autoFocus />
        </FormDialog>
      )}
      {step !== null && typeof step === "object" && (
        <FormDialog
          title={m.gatePage.changeOne(step.name)}
          close={close}
          send={(values) => (api, path) =>
            api.PUT(`${S}/gates/{gate_id}`, {
              params: { path: { ...path, gate_id: step.id } },
              body: { version: step.version, name: required(values, "name"), in_use: values.has("in_use") },
            })
          }
        >
          <Text name="name" label={m.gatePage.name} required maxLength={60} defaultValue={step.name} />
          <label className="tick">
            <input type="checkbox" name="in_use" defaultChecked={step.in_use} />
            {m.gatePage.inUse}
          </label>
        </FormDialog>
      )}
    </>
  );
}

function Incidents() {
  const mayClose = useMay("visitors.incident.close");
  const [closing, setClosing] = useState<Incident | null>(null);
  const query = usePages(["incidents"], (cursor) => (api, path) =>
    api.GET(`${S}/incidents`, { params: { path, query: { limit: 20, ...(cursor ? { cursor } : {}) } } }),
  );
  return (
    <section className="panel">
      <h2>{m.gatePage.incidents}</h2>
      {query.isPending && <Loading />}
      {query.isError && <Failure error={query.error} retry={() => void query.refetch()} />}
      {query.rows?.length === 0 && <p className="quiet">{m.gatePage.noIncidents}</p>}
      <ul className="parts">
        {query.rows?.map((one) => (
          <li key={one.id}>
            <span>
              <strong>{m.incidentKind[one.kind]}</strong>{" "}
              <Badge tone={one.closed_at ? "plain" : "warn"}>{one.closed_at ? m.gatePage.done : m.gatePage.open}</Badge>
              <span className="under">{one.description}</span>
              <span className="quiet under">
                {[formatInstant(one.reported_at), one.gate, one.reported_by].filter(Boolean).join(", ")}
              </span>
              {one.outcome && <span className="under">{m.gatePage.outcomeOf(one.outcome)}</span>}
            </span>
            {mayClose && !one.closed_at && (
              <Button
                aria-label={m.gatePage.closeOne(m.incidentKind[one.kind])}
                onClick={() => setClosing(one)}
              >
                {m.gatePage.close}
              </Button>
            )}
          </li>
        ))}
      </ul>
      {query.hasNextPage && (
        <Button busy={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
      {closing && (
        <FormDialog
          title={m.gatePage.closeOne(m.incidentKind[closing.kind])}
          submit={m.gatePage.close}
          close={() => setClosing(null)}
          send={(values) => (api, path) =>
            api.POST(`${S}/incidents/{incident_id}/close`, {
              params: { path: { ...path, incident_id: closing.id } },
              body: { outcome: required(values, "outcome") },
            })
          }
        >
          <p>{closing.description}</p>
          <Text name="outcome" label={m.gatePage.outcome} required minLength={3} maxLength={500} autoFocus />
        </FormDialog>
      )}
    </section>
  );
}
