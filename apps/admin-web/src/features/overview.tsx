import type { Schemas } from "@hsp/api-client";
import { Loading } from "@hsp/ui-web";
import { Link } from "@tanstack/react-router";

import { S, useMay, useMySocieties, useRead, useSocietyId } from "../app/api";
import { m } from "../i18n";
import { ContractsToWatch } from "./contracts";
import { asTree, useNodes, useProfile } from "./queries";

export function OverviewPage() {
  const societyId = useSocietyId();
  const name = useMySocieties().data?.items.find((society) => society.society_id === societyId)?.name;
  const seesOffice = useMay("society.structure.read");
  return (
    <>
      <h1>{name}</h1>
      {seesOffice ? <Office /> : <p className="lead">{m.overview.nothing}</p>}
    </>
  );
}

function Office() {
  const societyId = useSocietyId();
  const nodes = useNodes();
  const profile = useProfile();
  const confirmations = useRead(
    ["register", "confirmations"],
    (api, path) => api.GET(`${S}/register-confirmations`, { params: { path } }),
    useMay("property.register.read"),
  );
  const committee = useRead(
    ["committee"],
    (api, path) => api.GET(`${S}/office-holdings`, { params: { path } }),
    useMay("committee.holding.read"),
  );
  const parts = new Map(confirmations.data?.items.map((row) => [row.part, row]));
  const count = (part: Schemas["RegisterPart"]) => parts.get(part)?.records_now ?? 0;
  const mayManage = useMay("society.structure.manage");
  const seesContracts = useMay("assets.contract.read");
  if (nodes.isPending || profile.isPending) return <Loading />;
  const top = asTree(nodes.data ?? []).filter(({ depth }) => depth === 0);
  const flats = top.reduce((sum, { units }) => sum + units, 0);
  const params = { societyId };
  const steps = [
    { key: "details", to: "/s/$societyId/settings", done: Boolean(profile.data?.details) },
    { key: "buildings", to: "/s/$societyId/buildings", done: flats > 0 },
    { key: "register", to: "/s/$societyId/import", done: count("owners") > 0 },
    { key: "committee", to: "/s/$societyId/committee", done: committee.data ? committee.data.holdings.length > 0 : false },
    {
      key: "confirm",
      to: "/s/$societyId/registers",
      done: (["owners", "residents", "members"] as const).every((part) => parts.get(part)?.confirmed_at),
    },
  ] as const;
  return (
    <>
      <dl className="figures">
        <div>
          <dt>{m.overview.flats}</dt>
          <dd>{flats}</dd>
        </div>
        <div>
          <dt>{m.overview.buildings}</dt>
          <dd>{(nodes.data ?? []).filter((node) => node.kind === "tower" || node.kind === "building").length}</dd>
        </div>
      </dl>
      {seesContracts && <ContractsToWatch />}
      {mayManage && steps.some((step) => !step.done) && (
        <section className="panel">
          <h2>{m.overview.start}</h2>
          <p className="quiet">{m.overview.startHelp}</p>
          <ol className="steps">
            {steps.map(({ key, to, done }) => (
              <li key={key} className={done ? "done" : ""}>
                <Link to={to} params={params}>
                  {m.overview.steps[key]}
                </Link>
                <span className="quiet">{done ? m.overview.done : m.overview.steps[`${key}Help`]}</span>
              </li>
            ))}
          </ol>
        </section>
      )}
    </>
  );
}
