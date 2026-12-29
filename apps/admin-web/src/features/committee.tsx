import type { Schemas } from "@hsp/api-client";
import { formatDay, today } from "@hsp/domain";
import { Badge, Button, Failure, Loading } from "@hsp/ui-web";
import { useState } from "react";

import { useMay } from "../app/api";
import { S, useRead } from "../app/calls";
import { entry, FormDialog, Pick, ReasonDialog, required, Text } from "../app/form";
import { m } from "../i18n";
import { type Person, PersonPicker } from "./person-picker";
import { period } from "./register";

type Holding = Schemas["HoldingView"];
type Term = Schemas["TermView"];
type Step =
  | { what: "term"; term: Term | null }
  | { what: "propose" }
  | { what: "approve" | "reject" | "end"; row: Holding };

export function CommitteePage() {
  const may = {
    term: useMay("committee.term.manage"),
    propose: useMay("committee.holding.create"),
    decide: useMay("committee.holding.approve"),
    decideAsChairman: useMay("committee.holding.confirm"),
    end: useMay("committee.holding.cancel"),
  };
  const [step, setStep] = useState<Step | null>(null);
  const query = useRead(["committee"], (api, path) => api.GET(`${S}/office-holdings`, { params: { path } }));
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const { terms, holdings } = query.data;
  const over = (row: Holding) => row.until !== null && row.until <= today();
  const waiting = holdings.filter((row) => row.status === "proposed");
  const now = holdings.filter((row) => row.status === "approved" && !over(row));
  const past = holdings.filter((row) => row.status === "approved" && over(row));
  const close = () => setStep(null);
  return (
    <>
      <div className="page-head">
        <h1>{m.committee.title}</h1>
        <div className="actions">
          {may.propose && terms.length > 0 && (
            <Button look="main" onClick={() => setStep({ what: "propose" })}>
              {m.committee.propose}
            </Button>
          )}
          {may.term && (
            <Button look={terms.length ? "plain" : "main"} onClick={() => setStep({ what: "term", term: null })}>
              {m.committee.addTerm}
            </Button>
          )}
        </div>
      </div>
      {terms.length === 0 && (
        <div className="empty">
          <h2>{m.committee.empty}</h2>
          <p>{m.committee.emptyHelp}</p>
        </div>
      )}
      {waiting.length > 0 && (
        <section className="panel">
          <h2>{m.committee.waiting}</h2>
          <ul className="rows">
            {waiting.map((row) => (
              <li key={row.id}>
                <span>
                  <strong>{row.display_name}</strong> {m.committee.as(m.office[row.office], m.holdingKind[row.kind])}
                </span>
                <span className="row-actions">
                  {row.proposed_by_me && <Badge tone="plain">{m.committee.byYou}</Badge>}
                  {!row.proposed_by_me && may.decide && (row.office === "chairman" || may.decideAsChairman) && (
                    <>
                      <Button onClick={() => setStep({ what: "approve", row })}>{m.common.agree}</Button>
                      <Button onClick={() => setStep({ what: "reject", row })}>{m.common.refuse}</Button>
                    </>
                  )}
                </span>
                <span className="quiet">
                  {period(row)}. {row.reason}
                </span>
              </li>
            ))}
          </ul>
          <p className="quiet">{m.committee.whoDecides}</p>
        </section>
      )}
      {terms.length > 0 && (
        <section className="seats">
          {(Object.keys(m.office) as Holding["office"][]).map((office) => {
            const holders = now.filter((row) => row.office === office);
            return (
              <div key={office} className="panel">
                <h2>{m.office[office]}</h2>
                {holders.length === 0 && <p className="quiet">{m.committee.vacant}</p>}
                {holders.map((row) => (
                  <div key={row.id} className="entry">
                    <strong>{row.display_name}</strong>
                    <p className="quiet">
                      {m.holdingKind[row.kind]}. {period(row)}
                    </p>
                    {!row.signs_in && <Badge tone="warn">{m.committee.noLogin}</Badge>}
                    {may.end && (
                      <button type="button" className="as-link" onClick={() => setStep({ what: "end", row })}>
                        {m.committee.leave}
                      </button>
                    )}
                  </div>
                ))}
              </div>
            );
          })}
        </section>
      )}
      {terms.length > 0 && (
        <section className="panel">
          <h2>{m.committee.terms}</h2>
          <ul className="rows">
            {terms.map((term) => (
              <li key={term.id}>
                <span>
                  {m.flat.since(formatDay(term.starts_on))}
                  {term.planned_end && `, ${m.committee.planned(formatDay(term.planned_end))}`}
                </span>
                <span className="row-actions">
                  {may.term && <Button onClick={() => setStep({ what: "term", term })}>{m.common.change}</Button>}
                </span>
                <span className="quiet">
                  {[m.termBasis[term.basis], term.document].filter(Boolean).join(". ")}
                </span>
              </li>
            ))}
          </ul>
          {past.length > 0 && (
            <details>
              <summary>{m.committee.past(past.length)}</summary>
              <ul className="rows">
                {past.map((row) => (
                  <li key={row.id} className="past">
                    <span>
                      {row.display_name}, {m.office[row.office].toLowerCase()}
                    </span>
                    <span className="quiet">
                      {period(row)}
                      {row.end_reason && `. ${row.end_reason}`}
                    </span>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </section>
      )}
      {step?.what === "term" && <TermDialog term={step.term} close={close} />}
      {step?.what === "propose" && <Propose terms={terms} close={close} />}
      {step?.what === "end" && (
        <FormDialog
          title={m.committee.leaveTitle(step.row.display_name)}
          submit={m.common.end}
          close={close}
          send={(values) => (api, path) =>
            api.POST(`${S}/office-holdings/{holding_id}/end`, {
              params: { path: { ...path, holding_id: step.row.id } },
              body: { on: required(values, "on"), reason: required(values, "reason") },
            })
          }
        >
          <p>{m.committee.leaveHelp}</p>
          <Text name="on" label={m.common.on} type="date" required defaultValue={today()} />
          <Text name="reason" label={m.common.reason} required minLength={3} />
        </FormDialog>
      )}
      {(step?.what === "approve" || step?.what === "reject") && (
        <ReasonDialog
          title={`${step.row.display_name}, ${m.office[step.row.office].toLowerCase()}`}
          submit={step.what === "approve" ? m.common.agree : m.common.refuse}
          close={close}
          send={(reason) => (api, path) =>
            api.POST(`${S}/office-holdings/{holding_id}/${step.what}`, {
              params: { path: { ...path, holding_id: step.row.id } },
              body: { reason },
            })
          }
        />
      )}
    </>
  );
}

function TermDialog({ term, close }: { term: Term | null; close: () => void }) {
  return (
    <FormDialog
      title={term ? m.committee.changeTerm : m.committee.addTerm}
      close={close}
      send={(values) => (api, path) => {
        const body = {
          starts_on: required(values, "starts_on"),
          planned_end: entry(values, "planned_end"),
          basis: required(values, "basis") as Term["basis"],
          document: entry(values, "document"),
        };
        return term
          ? api.PUT(`${S}/committee-terms/{term_id}`, {
              params: { path: { ...path, term_id: term.id } },
              body: { ...body, version: term.version },
            })
          : api.POST(`${S}/committee-terms`, { params: { path }, body });
      }}
    >
      <Pick name="basis" label={m.committee.basis} options={m.termBasis} defaultValue={term?.basis ?? "election"} />
      <div className="pair">
        <Text
          name="starts_on"
          label={m.committee.starts}
          type="date"
          required
          defaultValue={term?.starts_on ?? today()}
        />
        <Text
          name="planned_end"
          label={m.committee.plannedEnd}
          help={m.committee.plannedHelp}
          type="date"
          defaultValue={term?.planned_end ?? ""}
        />
      </div>
      <Text
        name="document"
        label={m.register.document}
        help={m.common.optional}
        defaultValue={term?.document ?? ""}
      />
    </FormDialog>
  );
}

function Propose({ terms, close }: { terms: Term[]; close: () => void }) {
  const [who, setWho] = useState<Person | null>(null);
  const [kind, setKind] = useState<Holding["kind"]>("elected");
  return (
    <FormDialog
      title={m.committee.propose}
      submit={m.common.propose}
      close={close}
      send={(values) => (api, path) =>
        api.POST(`${S}/office-holdings`, {
          params: { path },
          body: {
            term_id: required(values, "term_id"),
            party_id: who?.id ?? "",
            office: required(values, "office") as Holding["office"],
            kind,
            since: required(values, "since"),
            until: entry(values, "until"),
            reason: required(values, "reason"),
          },
        })
      }
    >
      <PersonPicker name="party_id" label={m.people.person} value={who} choose={setWho} />
      <div className="pair">
        <Pick name="office" label={m.committee.office} options={m.office} />
        <Pick
          name="kind"
          label={m.committee.how}
          options={m.holdingKind}
          value={kind}
          onChange={(event) => setKind(event.target.value as Holding["kind"])}
        />
      </div>
      <Pick
        name="term_id"
        label={m.committee.term}
        options={Object.fromEntries(terms.map((term) => [term.id, m.flat.since(formatDay(term.starts_on))]))}
      />
      <div className="pair">
        <Text name="since" label={m.common.since} type="date" required defaultValue={today()} />
        {kind === "acting" && <Text name="until" label={m.common.until} type="date" required />}
      </div>
      <Text name="reason" label={m.committee.resolution} required minLength={3} maxLength={500} />
    </FormDialog>
  );
}
