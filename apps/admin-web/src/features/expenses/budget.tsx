import type { Schemas } from "@hsp/api-client";
import { fieldErrors, formatMoney, isNothing, today } from "@hsp/domain";
import { Button, Failure, Loading } from "@hsp/ui-web";
import { useState } from "react";

import { S, useChange, useMay, useRead, useSocietyId } from "../../app/api";
import { entry, FormDialog, FormErrors, ReasonDialog, Text } from "../../app/form";
import { m, words } from "../../i18n";
import { Figure, NotStarted, typedAmount, useAccounts, useFunds, useYears, yearOf } from "../books/shared";

type Budget = Schemas["BudgetView"];
type Draft = Schemas["BudgetDraft"];
type Row = Schemas["BudgetRowView"];

export function BudgetPage() {
  const years = useYears();
  const [chosen, setChosen] = useState("");
  const [editing, setEditing] = useState(false);
  const mayPrepare = useMay("expenses.budget.prepare");
  const year = years.data?.items.find((one) => one.id === chosen) ?? yearOf(years.data?.items ?? [], today());
  const query = useRead(
    ["expenses", "budget", year?.id],
    (api, path) => api.GET(`${S}/budget`, { params: { path, query: { year_id: year!.id } } }),
    Boolean(year),
  );
  if (years.isError) return <Failure error={years.error} />;
  if (years.isPending) return <Loading />;
  if (!year)
    return (
      <>
        <h1>{m.budget.title}</h1>
        <NotStarted />
      </>
    );
  const budget = query.data;
  if (editing && budget) return <BudgetForm budget={budget} label={year.label} close={() => setEditing(false)} />;
  return (
    <>
      <div className="page-head">
        <h1>{m.budget.title}</h1>
        {mayPrepare && budget && budget.draft?.status !== "submitted" && (
          <Button look="main" onClick={() => setEditing(true)}>
            {budget.draft ? m.budget.changeDraft : m.budget.enter}
          </Button>
        )}
      </div>
      <p className="lead">{m.budget.lead}</p>
      {years.data.items.length > 1 && (
        <select className="search" aria-label={m.budget.year} value={year.id} onChange={(event) => setChosen(event.target.value)}>
          {years.data.items.map((one) => (
            <option key={one.id} value={one.id}>
              {one.label}
            </option>
          ))}
        </select>
      )}
      {query.isError && <Failure error={query.error} />}
      {query.isPending && <Loading />}
      {budget?.draft && <DraftPanel draft={budget.draft} />}
      {budget && (
        <>
          <p className={budget.decision ? "quiet" : "notice warn"}>
            {budget.decision ? m.budget.decided(budget.decision) : m.budget.none}
          </p>
          <Table title={m.budget.spending} rows={budget.rows.filter((row) => !row.income)} waiting />
          <Table title={m.budget.income} rows={budget.rows.filter((row) => row.income)} />
        </>
      )}
    </>
  );
}

function Table({ title, rows, waiting = false }: { title: string; rows: Row[]; waiting?: boolean }) {
  if (rows.length === 0) return null;
  return (
    <div className="scroll">
      <table className="figures-table">
        <caption>{title}</caption>
        <thead>
          <tr>
            <th scope="col">{m.budget.what}</th>
            {[m.budget.planned, m.budget.actual, ...(waiting ? [m.budget.waiting] : []), m.budget.left].map((name) => (
              <th key={name} scope="col" className="figure">
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            // Only spending can go too far.
            <tr key={`${row.account_id}-${row.fund_id}`} className={waiting && row.left.startsWith("-") ? "off" : ""}>
              <th scope="row">
                {row.name}
                <span className="quiet under">{row.fund}</span>
              </th>
              <Figure of={row.planned} />
              <Figure of={row.actual} />
              {waiting && <Figure of={row.waiting} blank />}
              <Figure of={row.left} />
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

type Done = Schemas["DoneView"];

function DraftPanel({ draft }: { draft: Draft }) {
  const params = { path: { society_id: useSocietyId(), budget_id: draft.id } };
  const mayPrepare = useMay("expenses.budget.prepare");
  const mayApprove = useMay("expenses.budget.approve");
  const accounts = useAccounts().data?.items;
  const funds = useFunds().data?.items;
  const [step, setStep] = useState<"approve" | "reject" | null>(null);
  const move = useChange<Done, "submit" | "withdraw">((what) => (api) => api.POST(`${S}/budgets/{budget_id}/${what}`, { params }));
  const waits = draft.status === "submitted";
  const wrong = Object.values(fieldErrors(move.error));
  return (
    <section className="panel next">
      <h2>{waits ? m.budget.waits : m.budget.draft}</h2>
      {draft.decision_reason && !waits && <p className="notice warn">{m.decided.sentBack(draft.decision_reason)}</p>}
      <p className="quiet">
        {draft.prepared_by_me ? m.decided.preparedByMe : m.decided.prepared(draft.prepared_by)}
        {draft.decision && `. ${m.budget.decided(draft.decision)}`}
      </p>
      <ul className="rows">
        {draft.lines.map((line) => (
          <li key={`${line.account_id}-${line.fund_id}`}>
            <span>
              {accounts?.find((one) => one.id === line.account_id)?.name}
              <span className="quiet under">{funds?.find((one) => one.id === line.fund_id)?.name}</span>
            </span>
            <strong>{formatMoney(String(line.amount))}</strong>
          </li>
        ))}
      </ul>
      {move.isError && <Failure error={move.error} />}
      {wrong.length > 0 && <p className="field-error">{wrong.map((code) => words.fields[code] ?? words.fields.other).join(". ")}</p>}
      <div className="actions">
        {waits && mayApprove && !draft.prepared_by_me && (
          <>
            <Button look="main" onClick={() => setStep("approve")}>
              {m.budget.approve}
            </Button>
            <Button onClick={() => setStep("reject")}>{m.vendorBills.reject}</Button>
          </>
        )}
        {mayPrepare && !waits && (
          <Button look="main" busy={move.isPending} onClick={() => move.mutate("submit")}>
            {m.vendorBills.handIn}
          </Button>
        )}
        {mayPrepare && (
          <Button busy={move.isPending} onClick={() => move.mutate("withdraw")}>
            {waits ? m.vendorBills.takeBack : m.vendorBills.drop}
          </Button>
        )}
      </div>
      {step === "approve" && (
        <FormDialog<Done>
          title={m.budget.approve}
          submit={m.budget.approve}
          close={() => setStep(null)}
          send={() => (api) => api.POST(`${S}/budgets/{budget_id}/approve`, { params })}
        >
          <p>{m.budget.approveHelp}</p>
        </FormDialog>
      )}
      {step === "reject" && (
        <ReasonDialog<Done>
          title={m.vendorBills.reject}
          submit={m.vendorBills.reject}
          help={m.vendorBills.rejectHelp}
          close={() => setStep(null)}
          send={(reason) => (api) => api.POST(`${S}/budgets/{budget_id}/reject`, { params, body: { reason } })}
        />
      )}
    </section>
  );
}

/** Every account of the general fund, and every fund that is spent directly. */
function BudgetForm({ budget, label, close }: { budget: Budget; label: string; close: () => void }) {
  const accounts = useAccounts();
  const funds = useFunds();
  const save = useChange<Draft, Schemas["BudgetInput"]>((body) => (api, path) => api.PUT(`${S}/budget`, { params: { path }, body }), close);
  if (!accounts.data || !funds.data) return <Loading />;
  const general = funds.data.items.find((fund) => fund.general);
  const names = new Map(accounts.data.items.map((one) => [one.id, one]));
  const planned = new Map(
    (budget.draft?.lines ?? budget.rows.map((row) => ({ ...row, amount: row.planned }))).map((line) => [
      `${line.account_id}|${line.fund_id}`,
      String(line.amount),
    ]),
  );
  const usual = [
    ...accounts.data.items
      .filter((one) => (one.type === "income" || one.type === "expense") && one.active && !one.heading)
      .map((one) => `${one.id}|${general?.id}`),
    ...funds.data.items.filter((fund) => fund.active && fund.treatment === "direct").map((fund) => `${fund.balance_account_id}|${fund.id}`),
  ];
  const places = [...new Set([...usual, ...planned.keys()])].map((key) => {
    const [account = "", fund = ""] = key.split("|");
    return { key, account, fund, about: names.get(account), fundName: funds.data.items.find((one) => one.id === fund)?.name ?? "" };
  });
  const part = (title: string, rows: typeof places) => (
    <section className="panel">
      <h2>{title}</h2>
      <ul className="rows">
        {rows.map(({ key, fund, about, fundName }) => {
          const name = fund === general?.id ? (about?.name ?? "") : `${about?.name}, ${fundName}`;
          return (
            <li key={key}>
              <span>
                {about?.name}
                <span className="quiet under">{fundName}</span>
              </span>
              <input
                className="figure"
                name={key}
                size={12}
                inputMode="decimal"
                autoComplete="off"
                maxLength={20}
                aria-label={m.budget.amount(name)}
                defaultValue={isNothing(planned.get(key) ?? "0") ? "" : planned.get(key)}
              />
            </li>
          );
        })}
      </ul>
    </section>
  );
  const income = places.filter((one) => one.about?.type === "income");
  return (
    <div className="narrow-page">
      <h1>
        {m.budget.title}, {label}
      </h1>
      <p className="lead">{m.budget.editHelp}</p>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          const values = new FormData(event.currentTarget);
          save.mutate({
            year_id: budget.year_id,
            version: budget.draft?.version ?? 0,
            decision: entry(values, "decision"),
            lines: places.flatMap(({ key, account, fund }) => {
              const amount = entry(values, key);
              return amount && !isNothing(typedAmount(amount)) ? [{ account_id: account, fund_id: fund, amount: typedAmount(amount) }] : [];
            }),
          });
        }}
      >
        <FormErrors value={fieldErrors(save.error)}>
          {part(m.budget.spending, places.filter((one) => one.about?.type !== "income"))}
          {part(m.budget.income, income)}
          <section className="panel">
            <Text name="decision" label={m.budget.decision} defaultValue={budget.draft?.decision ?? ""} />
          </section>
          {save.isError && <Failure error={save.error} />}
          <div className="actions">
            <Button type="submit" look="main" busy={save.isPending}>
              {m.vendorBills.save}
            </Button>
            <Button onClick={close}>{m.common.cancel}</Button>
          </div>
        </FormErrors>
      </form>
    </div>
  );
}
