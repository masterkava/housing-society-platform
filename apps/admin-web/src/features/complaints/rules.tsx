import type { Schemas } from "@hsp/api-client";
import { Button, Failure, Loading } from "@hsp/ui-web";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { S, useMay, useRead, useSocietyId } from "../../app/api";
import { entry, FormDialog, Pick, required, Text } from "../../app/form";
import { m } from "../../i18n";

type Rule = Schemas["ComplaintRuleView"];

/** How long each kind may take, and who gets it. */
export function RulesPage() {
  const societyId = useSocietyId();
  const mayManage = useMay("complaints.rule.manage");
  const [changing, setChanging] = useState<Rule | null>(null);
  const query = useRead(["complaints", "rules"], (api, path) =>
    api.GET(`${S}/complaint-rules`, { params: { path } }),
  );
  return (
    <>
      <Link to="/s/$societyId/complaints" params={{ societyId }} className="back">
        {m.complaints.title}
      </Link>
      <h1>{m.complaints.rules}</h1>
      <p className="lead">{m.complaints.rulesLead}</p>
      {query.isPending && <Loading />}
      {query.isError && <Failure error={query.error} retry={() => void query.refetch()} />}
      {query.data && (
        <section className="panel scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">{m.complaints.kind}</th>
                <th scope="col">{m.complaints.normal}</th>
                <th scope="col">{m.complaints.urgent}</th>
                <th scope="col">{m.complaints.goesTo}</th>
                {mayManage && <td />}
              </tr>
            </thead>
            <tbody>
              {query.data.items.map((rule) => (
                <tr key={rule.category}>
                  <th scope="row">{m.complaintCategory[rule.category]}</th>
                  <td className="nowrap">{m.complaints.hours(rule.normal_hours)}</td>
                  <td className="nowrap">{m.complaints.hours(rule.urgent_hours)}</td>
                  <td>
                    {rule.assignee === null
                      ? m.complaints.office
                      : rule.assignee_left
                        ? m.complaints.left(rule.assignee)
                        : rule.assignee}
                  </td>
                  {mayManage && (
                    <td>
                      <Button
                        aria-label={`${m.common.change} ${m.complaintCategory[rule.category]}`}
                        onClick={() => setChanging(rule)}
                      >
                        {m.common.change}
                      </Button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
      {changing && <RuleDialog rule={changing} close={() => setChanging(null)} />}
    </>
  );
}

function RuleDialog({ rule, close }: { rule: Rule; close: () => void }) {
  const people = useRead(["complaints", "assignees", null], (api, path) =>
    api.GET(`${S}/complaint-assignees`, { params: { path } }),
  );
  const names = Object.fromEntries(people.data?.items.map((one) => [one.user_id, one.name]) ?? []);
  if (people.isPending) return null;
  return (
    <FormDialog<Schemas["ComplaintRules"]>
      title={m.complaints.ruleTitle(m.complaintCategory[rule.category])}
      close={close}
      send={(values) => (api, path) =>
        api.PUT(`${S}/complaint-rules`, {
          params: { path },
          body: {
            category: rule.category,
            version: rule.version,
            normal_hours: Number(required(values, "normal_hours")),
            urgent_hours: Number(required(values, "urgent_hours")),
            assignee_id: entry(values, "assignee_id"),
          },
        })
      }
    >
      <div className="pair">
        <Text
          name="normal_hours"
          type="number"
          min={1}
          max={2160}
          label={m.complaints.normalHours}
          required
          defaultValue={rule.normal_hours}
        />
        <Text
          name="urgent_hours"
          type="number"
          min={1}
          max={2160}
          label={m.complaints.urgentHours}
          required
          defaultValue={rule.urgent_hours}
        />
      </div>
      <Pick
        name="assignee_id"
        label={m.complaints.goesTo}
        options={{ "": m.complaints.office, ...names }}
        defaultValue={rule.assignee_id && names[rule.assignee_id] ? rule.assignee_id : ""}
      />
    </FormDialog>
  );
}
