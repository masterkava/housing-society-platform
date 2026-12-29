import { formatDay, formatMoney } from "@hsp/domain";
import { Badge, Button, Failure, Loading } from "@hsp/ui-web";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { S, useMay, useSocietyId } from "../../app/api";
import { FormDialog, Pick, required, Text } from "../../app/form";
import { m } from "../../i18n";
import { type Deposit, Facts, type Fund, NotStarted, typedAmount, useDeposits, useFunds } from "./shared";

export function FundsPage() {
  const societyId = useSocietyId();
  const mayManage = useMay("accounting.chart.manage");
  const funds = useFunds();
  const deposits = useDeposits();
  const [step, setStep] = useState<{ fund?: Fund } | { deposit?: Deposit; kind: "deposit" } | null>(null);
  const failed = funds.error ?? deposits.error;
  if (failed) return <Failure error={failed} />;
  if (!funds.data || !deposits.data) return <Loading />;
  const names = new Map(funds.data.items.map((fund) => [fund.id, fund.name]));
  const close = () => setStep(null);
  if (names.size === 0)
    return (
      <>
        <h1>{m.funds.title}</h1>
        <NotStarted />
      </>
    );
  return (
    <>
      <h1>{m.funds.title}</h1>
      <section className="panel">
        <div className="page-head">
          <h2>{m.funds.funds}</h2>
          {mayManage && <Button onClick={() => setStep({})}>{m.funds.addFund}</Button>}
        </div>
        <ul className="rows">
          {funds.data.items.map((fund) => (
            <li key={fund.id}>
              <span>
                <Link
                  to="/s/$societyId/accounts/$accountId"
                  params={{ societyId, accountId: fund.balance_account_id }}
                >
                  <strong>{fund.name}</strong>
                </Link>{" "}
                {!fund.active && <Badge tone="plain">{m.chart.retired}</Badge>}
              </span>
              {mayManage && (
                <button
                  type="button"
                  className="as-link"
                  aria-label={m.funds.change(fund.name)}
                  onClick={() => setStep({ fund })}
                >
                  {m.common.change}
                </button>
              )}
              <span className="quiet">
                {fund.purpose}. {fund.general ? m.funds.general : m.treatment[fund.treatment]}.
              </span>
            </li>
          ))}
        </ul>
      </section>
      <section className="panel">
        <div className="page-head">
          <h2>{m.funds.deposits}</h2>
          {mayManage && <Button onClick={() => setStep({ kind: "deposit" })}>{m.funds.addDeposit}</Button>}
        </div>
        <p className="quiet">{m.funds.depositsHelp}</p>
        {deposits.data.items.length === 0 && <p>{m.funds.noDeposits}</p>}
        <div className="certificates">
          {deposits.data.items.map((deposit) => (
            <article key={deposit.id}>
              <h3>{deposit.reference}</h3>
              <p className="quiet">
                {deposit.bank}, {names.get(deposit.fund_id)}
              </p>
              <Facts
                items={[
                  [m.funds.principal, formatMoney(deposit.principal)],
                  [m.funds.rate, deposit.rate],
                  [m.funds.matures, formatDay(deposit.matures_on)],
                  [m.funds.interest, m.funds.interests[deposit.interest]],
                  [m.funds.inBooks, formatMoney(deposit.in_books)],
                ]}
              />
              {mayManage && (
                <button
                  type="button"
                  className="as-link"
                  aria-label={m.funds.change(deposit.reference)}
                  onClick={() => setStep({ kind: "deposit", deposit })}
                >
                  {m.common.change}
                </button>
              )}
            </article>
          ))}
        </div>
      </section>
      {step && "kind" in step && (
        <DepositDialog names={names} close={close} {...(step.deposit ? { deposit: step.deposit } : {})} />
      )}
      {step && !("kind" in step) && <FundDialog close={close} {...(step.fund ? { fund: step.fund } : {})} />}
    </>
  );
}

function FundDialog({ fund, close }: { fund?: Fund; close: () => void }) {
  return (
    <FormDialog
      title={fund ? m.funds.change(fund.name) : m.funds.addFund}
      close={close}
      send={(values) => (api, path) => {
        const body = {
          name: required(values, "name"),
          purpose: required(values, "purpose"),
          restricted: values.get("restricted") !== null,
          treatment: (fund?.general ? fund.treatment : required(values, "treatment")) as Fund["treatment"],
        };
        return fund
          ? api.PUT(`${S}/funds/{fund_id}`, {
              params: { path: { ...path, fund_id: fund.id } },
              body: { ...body, version: fund.version, active: fund.general || values.get("active") !== null },
            })
          : api.POST(`${S}/funds`, {
              params: { path },
              body: { ...body, account_code: required(values, "account_code") },
            });
      }}
    >
      <Text name="name" label={m.chart.name} required maxLength={100} defaultValue={fund?.name} autoFocus />
      <Text name="purpose" label={m.funds.purpose} required defaultValue={fund?.purpose} />
      {!fund && <Text name="account_code" label={m.funds.balanceCode} required maxLength={20} />}
      {!fund?.general && (
        <Pick
          name="treatment"
          label={m.funds.treatment}
          help={m.funds.treatmentHelp}
          options={m.treatment}
          defaultValue={fund?.treatment}
        />
      )}
      <label className="tick">
        <input type="checkbox" name="restricted" defaultChecked={fund?.restricted ?? true} />
        {m.funds.restricted}
      </label>
      {fund && !fund.general && (
        <label className="tick">
          <input type="checkbox" name="active" defaultChecked={fund.active} />
          {m.chart.inUse}
        </label>
      )}
    </FormDialog>
  );
}

function DepositDialog(props: { deposit?: Deposit; names: Map<string, string>; close: () => void }) {
  const { deposit } = props;
  return (
    <FormDialog
      title={deposit ? m.funds.change(deposit.reference) : m.funds.addDeposit}
      close={props.close}
      send={(values) => (api, path) => {
        const body = {
          fund_id: required(values, "fund_id"),
          bank: required(values, "bank"),
          reference: required(values, "reference"),
          principal: typedAmount(required(values, "principal")),
          rate: required(values, "rate"),
          starts_on: required(values, "starts_on"),
          matures_on: required(values, "matures_on"),
          interest: required(values, "interest") as Deposit["interest"],
        };
        return deposit
          ? api.PUT(`${S}/deposits/{deposit_id}`, {
              params: { path: { ...path, deposit_id: deposit.id } },
              body: { ...body, version: deposit.version },
            })
          : api.POST(`${S}/deposits`, { params: { path }, body });
      }}
    >
      <Pick
        name="fund_id"
        label={m.ledger.fund}
        options={Object.fromEntries(props.names)}
        defaultValue={deposit?.fund_id}
      />
      <div className="pair">
        <Text name="bank" label={m.funds.bank} required maxLength={100} defaultValue={deposit?.bank} />
        <Text name="reference" label={m.funds.certificate} required defaultValue={deposit?.reference} />
        <Text
          name="principal"
          label={m.funds.principal}
          required
          inputMode="decimal"
          defaultValue={deposit?.principal}
        />
        <Text name="rate" label={m.funds.rate} required inputMode="decimal" defaultValue={deposit?.rate} />
        <Text name="starts_on" label={m.funds.starts} type="date" required defaultValue={deposit?.starts_on} />
        <Text name="matures_on" label={m.funds.matures} type="date" required defaultValue={deposit?.matures_on} />
      </div>
      <Pick
        name="interest"
        label={m.funds.interest}
        options={m.funds.interests}
        defaultValue={deposit?.interest}
      />
    </FormDialog>
  );
}
