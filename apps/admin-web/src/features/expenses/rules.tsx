import type { Schemas } from "@hsp/api-client";
import { formatMoney } from "@hsp/domain";
import { Button, Failure, Loading } from "@hsp/ui-web";
import { useState } from "react";

import { S, useMay, useRead, useSocietyId } from "../../app/api";
import { entry, FormDialog, Pick, ReasonDialog, required, Text } from "../../app/form";
import { m } from "../../i18n";
import { Facts, typedAmount } from "../books/shared";

type Policy = Schemas["SpendingPolicyView"];
type Rules = Omit<Schemas["SpendingPolicyInput"], "decision">;

function RuleFacts({ of }: { of: Rules }) {
  return (
    <Facts
      items={[
        [m.spendingRules.above, of.second_above ? formatMoney(String(of.second_above)) : m.spendingRules.never],
        [m.spendingRules.alone, of.alone_up_to ? formatMoney(String(of.alone_up_to)) : m.spendingRules.aloneNever],
        [m.spendingRules.restricted, of.restricted_second ? m.spendingRules.restrictedYes : m.spendingRules.restrictedNo],
        [m.spendingRules.over, m.spendingRules.overs[of.over_budget ?? "warn"]],
      ]}
    />
  );
}

export function SpendingRulesPage() {
  const societyId = useSocietyId();
  const mayPropose = useMay("expenses.policy.propose");
  const mayApprove = useMay("expenses.policy.approve");
  const [step, setStep] = useState<"propose" | "approve" | "refuse" | null>(null);
  const query = useRead(["expenses", "policy"], (api, path) => api.GET(`${S}/expense-policy`, { params: { path } }));
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const policy = query.data;
  const { proposed } = policy;
  const close = () => setStep(null);
  const params = { path: { society_id: societyId, policy_id: proposed?.id ?? "" } };
  return (
    <div className="narrow-page">
      <div className="page-head">
        <h1>{m.spendingRules.title}</h1>
        {mayPropose && !proposed && <Button onClick={() => setStep("propose")}>{m.spendingRules.propose}</Button>}
      </div>
      <p className="lead">{m.spendingRules.lead}</p>
      {proposed && (
        <section className="panel next">
          <h2>{proposed.proposed_by_me ? m.spendingRules.proposedByMe : m.spendingRules.proposed(proposed.proposed_by)}</h2>
          <RuleFacts of={proposed} />
          <p className="quiet spaced">{m.spendingRules.decided(proposed.decision)}</p>
          {mayApprove && !proposed.proposed_by_me && (
            <div className="actions">
              <Button look="main" onClick={() => setStep("approve")}>
                {m.spendingRules.approve}
              </Button>
              <Button onClick={() => setStep("refuse")}>{m.spendingRules.refuse}</Button>
            </div>
          )}
        </section>
      )}
      <section className="panel">
        <h2>{m.spendingRules.now}</h2>
        <RuleFacts of={policy} />
        <p className="quiet spaced">{policy.decision ? m.spendingRules.decided(policy.decision) : m.spendingRules.undecided}</p>
      </section>
      {step === "propose" && (
        <FormDialog<Policy>
          title={m.spendingRules.propose}
          close={close}
          send={(values) => (api, path) => {
            const amount = (name: string) => (entry(values, name) ? typedAmount(required(values, name)) : null);
            return api.POST(`${S}/expense-policies`, {
              params: { path },
              body: {
                second_above: amount("second_above"),
                alone_up_to: amount("alone_up_to"),
                restricted_second: values.get("restricted_second") === "yes",
                over_budget: required(values, "over_budget") as "warn" | "second",
                decision: required(values, "decision"),
              },
            });
          }}
        >
          <Text name="second_above" label={m.spendingRules.above} help={m.spendingRules.aboveHelp} inputMode="decimal" maxLength={20} defaultValue={policy.second_above ?? ""} />
          <Text name="alone_up_to" label={m.spendingRules.alone} help={m.spendingRules.aloneHelp} inputMode="decimal" maxLength={20} defaultValue={policy.alone_up_to ?? ""} />
          <Pick
            name="restricted_second"
            label={m.spendingRules.restricted}
            options={{ yes: m.spendingRules.restrictedYes, no: m.spendingRules.restrictedNo }}
            defaultValue={policy.restricted_second ? "yes" : "no"}
          />
          <Pick name="over_budget" label={m.spendingRules.over} options={m.spendingRules.overs} defaultValue={policy.over_budget} />
          <Text name="decision" label={m.spendingRules.decision} required minLength={3} maxLength={500} />
        </FormDialog>
      )}
      {step === "approve" && proposed && (
        <FormDialog<Policy>
          title={m.spendingRules.approve}
          submit={m.spendingRules.approve}
          close={close}
          send={() => (api) => api.POST(`${S}/expense-policies/{policy_id}/approve`, { params })}
        >
          <RuleFacts of={proposed} />
        </FormDialog>
      )}
      {step === "refuse" && proposed && (
        <ReasonDialog<Policy>
          title={m.spendingRules.refuse}
          submit={m.spendingRules.refuse}
          close={close}
          send={(reason) => (api) => api.POST(`${S}/expense-policies/{policy_id}/refuse`, { params, body: { reason } })}
        />
      )}
    </div>
  );
}
