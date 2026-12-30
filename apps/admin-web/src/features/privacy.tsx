import type { Schemas } from "@hsp/api-client";
import { formatDay, formatInstant } from "@hsp/domain";
import { Badge, Button, Failure, Loading } from "@hsp/ui-web";
import { useState } from "react";

import { S, useMay, usePages, useRead, useSocietyId } from "../app/api";
import { FormDialog, ReasonDialog, required, Text } from "../app/form";
import { m } from "../i18n";
import { Facts } from "./books/shared";

type Rules = Schemas["DeletionRulesView"];
type Kind = Schemas["DeletionKindView"];
type Step = { what: "propose" | "approve" | "refuse" | "stop"; kind: Kind };

export function PrivacyPage() {
  const decides = useMay("privacy.deletion.read");
  const sees = useMay("privacy.consent.read");
  return (
    <>
      <h1>{m.privacy.title}</h1>
      <p className="lead">{m.privacy.lead}</p>
      {decides && <Periods />}
      {sees && <Consents />}
      {decides && <Runs />}
    </>
  );
}

function Periods() {
  const [step, setStep] = useState<Step | null>(null);
  const query = useRead(["deletion", "rules"], (api, path) => api.GET(`${S}/deletion-rules`, { params: { path } }));
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const rules = query.data;
  const off = rules.items.every((one) => !one.active);
  return (
    <section className="panel">
      <h2>{m.privacy.periods}</h2>
      {off && <p className="notice">{m.privacy.off}</p>}
      <p>{m.privacy.lawyer}</p>
      <p className="quiet">{m.privacy.kept}</p>
      <ul className="rows">
        {rules.items.map((kind) => (
          <OneKind key={kind.kind} kind={kind} go={(what) => setStep({ what, kind })} />
        ))}
      </ul>
      {step && <Steps step={step} rules={rules} close={() => setStep(null)} />}
    </section>
  );
}

function OneKind({ kind, go }: { kind: Kind; go: (what: Step["what"]) => void }) {
  const mayPropose = useMay("privacy.deletion.propose");
  const mayApprove = useMay("privacy.deletion.approve");
  const mayStop = useMay("privacy.deletion.stop");
  const { active, proposed } = kind;
  const name = m.oldKind[kind.kind];
  return (
    <li>
      <strong>{name}</strong>
      <Badge tone={active ? "blue" : "plain"}>{active ? m.privacy.after(active.days) : m.privacy.isOff}</Badge>
      <span className="quiet">{m.privacy.help[kind.kind]}</span>
      <div className="whole">
        <p>{m.privacy.older(kind.older, kind.counted_days)}</p>
        {active && (
          <Facts
            items={[
              [m.privacy.confirmedBy, active.advice],
              [m.privacy.approvedBy, active.decided_by],
              [m.privacy.next, active.next_round_at && formatInstant(active.next_round_at)],
              [m.privacy.last, active.last_round_at && formatInstant(active.last_round_at)],
            ]}
          />
        )}
        {proposed && (
          <div className="notice">
            <strong>
              {proposed.proposed_by_me
                ? m.privacy.proposedByMe(proposed.days)
                : m.privacy.proposed(proposed.days, proposed.proposed_by)}
            </strong>
            <p>
              {m.privacy.confirmedBy}: {proposed.advice}
            </p>
            {mayApprove && !proposed.proposed_by_me && (
              <div className="row-actions">
                <Button look="main" aria-label={m.privacy.approveOne(name)} onClick={() => go("approve")}>
                  {m.privacy.approve}
                </Button>
                <Button aria-label={m.privacy.refuseOne(name)} onClick={() => go("refuse")}>
                  {m.privacy.refuse}
                </Button>
              </div>
            )}
          </div>
        )}
        <div className="row-actions">
          {mayPropose && !proposed && (
            <Button
              aria-label={active ? m.privacy.otherOne(name) : m.privacy.proposeOne(name)}
              onClick={() => go("propose")}
            >
              {active ? m.privacy.other : m.privacy.propose}
            </Button>
          )}
          {mayStop && active && (
            <Button aria-label={m.privacy.stopOne(name)} onClick={() => go("stop")}>
              {m.privacy.stop}
            </Button>
          )}
        </div>
      </div>
    </li>
  );
}

function Steps({ step: { what, kind }, rules, close }: { step: Step; rules: Rules; close: () => void }) {
  const societyId = useSocietyId();
  const { active, proposed } = kind;
  const name = m.oldKind[kind.kind];
  const params = (rule: { id: string } | null) => ({ path: { society_id: societyId, rule_id: rule?.id ?? "" } });
  if (what === "propose")
    return (
      <FormDialog<Rules>
        title={m.privacy.proposeOne(name)}
        submit={m.privacy.propose}
        close={close}
        send={(values) => (api, path) =>
          api.POST(`${S}/deletion-rules`, {
            params: { path },
            body: { kind: kind.kind, days: Number(required(values, "days")), advice: required(values, "advice") },
          })
        }
      >
        <p>{m.privacy.lawyer}</p>
        <Text
          name="days"
          label={m.privacy.period}
          help={m.privacy.periodHelp(rules.least_days, rules.most_days)}
          type="number"
          min={rules.least_days}
          max={rules.most_days}
          required
          defaultValue={active?.days ?? kind.suggested_days}
        />
        <Text name="advice" label={m.privacy.advice} help={m.privacy.adviceHelp} required minLength={3} maxLength={500} />
      </FormDialog>
    );
  if (what === "approve" && proposed)
    return (
      <FormDialog<Rules>
        title={m.privacy.approveAsk(name, proposed.days)}
        submit={m.privacy.approve}
        look="danger"
        close={close}
        send={() => (api) => api.POST(`${S}/deletion-rules/{rule_id}/approve`, { params: params(proposed) })}
      >
        <p>{m.privacy.older(kind.older, kind.counted_days)}</p>
        <p>
          {m.privacy.confirmedBy}: {proposed.advice}
        </p>
        <p>{m.privacy.approveHelp}</p>
      </FormDialog>
    );
  if (what === "refuse")
    return (
      <ReasonDialog<Rules>
        title={m.privacy.refuseOne(name)}
        submit={m.privacy.refuse}
        close={close}
        send={(reason) => (api) =>
          api.POST(`${S}/deletion-rules/{rule_id}/refuse`, { params: params(proposed), body: { reason } })
        }
      />
    );
  return (
    <ReasonDialog<Rules>
      title={m.privacy.stopOne(name)}
      submit={m.privacy.stop}
      help={m.privacy.stopHelp}
      close={close}
      send={(reason) => (api) =>
        api.POST(`${S}/deletion-rules/{rule_id}/stop`, { params: params(active), body: { reason } })
      }
    />
  );
}

function More({ query }: { query: Pick<ReturnType<typeof usePages>, "hasNextPage" | "isFetchingNextPage" | "fetchNextPage"> }) {
  if (!query.hasNextPage) return null;
  return (
    <Button busy={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
      {m.common.more}
    </Button>
  );
}

function Runs() {
  const query = usePages(["deletion", "runs"], (cursor) => (api, path) =>
    api.GET(`${S}/deletion-runs`, { params: { path, query: cursor ? { cursor } : {} } }),
  );
  return (
    <section className="panel">
      <h2>{m.privacy.runs}</h2>
      {query.isPending && <Loading />}
      {query.isError && <Failure error={query.error} retry={() => void query.refetch()} />}
      {query.rows?.length === 0 && <p className="quiet">{m.privacy.noRuns}</p>}
      {query.rows && query.rows.length > 0 && (
        <div className="scroll">
          <table className="figures-table">
            <thead>
              <tr>
                <th scope="col">{m.privacy.day}</th>
                <th scope="col">{m.privacy.what}</th>
                <th scope="col">{m.privacy.olderThan}</th>
                <th scope="col" className="figure">
                  {m.privacy.removed}
                </th>
              </tr>
            </thead>
            <tbody>
              {query.rows.map((run) => (
                <tr key={run.id}>
                  <th scope="row">{formatDay(run.on_day)}</th>
                  <td>{m.oldKind[run.kind]}</td>
                  <td>{formatInstant(run.older_than)}</td>
                  <td className="figure">{run.removed.toLocaleString("en-IN")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <More query={query} />
    </section>
  );
}

function Consents() {
  const query = usePages(["consent-records"], (cursor) => (api, path) =>
    api.GET(`${S}/consent-records`, { params: { path, query: cursor ? { cursor } : {} } }),
  );
  const latest = query.data?.pages[0] as Schemas["ConsentPage"] | undefined;
  return (
    <section className="panel">
      <h2>{m.privacy.consents}</h2>
      {query.isPending && <Loading />}
      {query.isError && <Failure error={query.error} retry={() => void query.refetch()} />}
      {latest && <p>{m.privacy.informed(latest.informed, latest.people)}</p>}
      {query.rows?.length === 0 && <p className="quiet">{m.privacy.noConsents}</p>}
      {query.rows && query.rows.length > 0 && (
        <div className="scroll">
          <table className="figures-table">
            <thead>
              <tr>
                <th scope="col">{m.privacy.who}</th>
                <th scope="col">{m.privacy.decision}</th>
                <th scope="col">{m.privacy.when}</th>
              </tr>
            </thead>
            <tbody>
              {query.rows.map((one) => (
                <tr key={one.id}>
                  <th scope="row">{one.name ?? m.privacy.unknownPerson}</th>
                  <td>{m.privacy.decisions[one.purpose][one.decision]}</td>
                  <td>{formatInstant(one.at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <More query={query} />
    </section>
  );
}
