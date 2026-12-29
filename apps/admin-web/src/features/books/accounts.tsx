import type { Schemas } from "@hsp/api-client";
import { formatDay, today } from "@hsp/domain";
import { Badge, Button, Failure, Loading } from "@hsp/ui-web";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { S, useMay, usePages, useRead, useSocietyId } from "../../app/api";
import { entry, FormDialog, Pick, required, Text } from "../../app/form";
import { m } from "../../i18n";
import { type Account, Balance, Figure, NotStarted, useAccounts, useFunds, useYears, yearOf } from "./shared";

const TYPES = ["asset", "liability", "equity", "income", "expense"] as const;

export function AccountsPage() {
  const mayManage = useMay("accounting.chart.manage");
  const query = useAccounts();
  const [step, setStep] = useState<Account | "add" | null>(null);
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const accounts = query.data.items;
  return (
    <>
      <div className="page-head">
        <h1>{m.chart.title}</h1>
        {mayManage && accounts.length > 0 && (
          <Button look="main" onClick={() => setStep("add")}>
            {m.chart.add}
          </Button>
        )}
      </div>
      {accounts.length === 0 ? <NotStarted /> : <p className="lead">{m.chart.lead}</p>}
      {TYPES.map((type) => {
        const ofType = accounts.filter((account) => account.type === type);
        const headings = ofType.filter((account) => account.heading);
        const alone = ofType.filter((account) => !account.heading && !account.parent_id);
        if (ofType.length === 0) return null;
        return (
          <section className="panel" key={type}>
            <h2>{m.accountType[type]}</h2>
            {alone.length > 0 && <AccountRows accounts={alone} change={mayManage ? setStep : null} />}
            {headings.map((heading) => (
              <div key={heading.id}>
                <h3 className="heading">
                  <span className="code-number">{heading.code}</span> {heading.name}
                  {mayManage && <ChangeButton account={heading} change={setStep} />}
                </h3>
                <AccountRows
                  accounts={ofType.filter((account) => account.parent_id === heading.id)}
                  change={mayManage ? setStep : null}
                />
              </div>
            ))}
          </section>
        );
      })}
      {step === "add" && <AddDialog accounts={accounts} close={() => setStep(null)} />}
      {step && step !== "add" && <ChangeDialog account={step} accounts={accounts} close={() => setStep(null)} />}
    </>
  );
}

function ChangeButton({ account, change }: { account: Account; change: (account: Account) => void }) {
  return (
    <button
      type="button"
      className="as-link"
      aria-label={m.chart.change(account.name)}
      onClick={() => change(account)}
    >
      {m.common.change}
    </button>
  );
}

function AccountRows(props: { accounts: Account[]; change: ((account: Account) => void) | null }) {
  const societyId = useSocietyId();
  return (
    <ul className="chart">
      {props.accounts.map((account) => (
        <li key={account.id}>
          <span className="code-number">{account.code}</span>
          <span>
            <Link to="/s/$societyId/accounts/$accountId" params={{ societyId, accountId: account.id }}>
              {account.name}
            </Link>{" "}
            {account.control && <span className="quiet">{m.chart.controlled[account.control]}</span>}{" "}
            {!account.active && <Badge tone="plain">{m.chart.retired}</Badge>}
          </span>
          {props.change && <ChangeButton account={account} change={props.change} />}
        </li>
      ))}
    </ul>
  );
}

const headingsOf = (accounts: Account[], type: Account["type"]) => ({
  "": m.chart.noHeading,
  ...Object.fromEntries(
    accounts
      .filter((account) => account.heading && account.type === type)
      .map((account) => [account.id, `${account.code} ${account.name}`]),
  ),
});

function AddDialog({ accounts, close }: { accounts: Account[]; close: () => void }) {
  const [type, setType] = useState<Account["type"]>("expense");
  const [heading, setHeading] = useState(false);
  return (
    <FormDialog
      title={m.chart.add}
      submit={m.common.add}
      close={close}
      send={(values) => (api, path) =>
        api.POST(`${S}/accounts`, {
          params: { path },
          body: {
            code: required(values, "code"),
            name: required(values, "name"),
            type,
            heading,
            parent_id: entry(values, "parent_id"),
            control: entry(values, "control") as Account["control"],
            money: entry(values, "money") as Account["money"],
          },
        })
      }
    >
      <div className="pair">
        <Text name="code" label={m.chart.code} required maxLength={20} autoFocus />
        <Text name="name" label={m.chart.name} required maxLength={100} />
      </div>
      <Pick
        name="type"
        label={m.chart.type}
        options={m.accountType}
        value={type}
        onChange={(event) => setType(event.target.value as Account["type"])}
      />
      <label className="tick">
        <input type="checkbox" checked={heading} onChange={(event) => setHeading(event.target.checked)} />
        {m.chart.isHeading}
      </label>
      {!heading && (
        <>
          <Pick name="parent_id" key={type} label={m.chart.heading} options={headingsOf(accounts, type)} />
          <div className="pair">
            <Pick name="control" label={m.chart.control} options={m.chart.controls} />
            {type === "asset" && <Pick name="money" label={m.chart.money} options={m.chart.moneys} />}
          </div>
        </>
      )}
    </FormDialog>
  );
}

function ChangeDialog(props: { account: Account; accounts: Account[]; close: () => void }) {
  const { account } = props;
  return (
    <FormDialog
      title={m.chart.change(account.name)}
      close={props.close}
      send={(values) => (api, path) =>
        api.PUT(`${S}/accounts/{account_id}`, {
          params: { path: { ...path, account_id: account.id } },
          body: {
            version: account.version,
            name: required(values, "name"),
            parent_id: entry(values, "parent_id"),
            active: values.get("active") !== null,
          },
        })
      }
    >
      <Text name="name" label={m.chart.name} required maxLength={100} defaultValue={account.name} autoFocus />
      {!account.heading && (
        <Pick
          name="parent_id"
          label={m.chart.heading}
          options={headingsOf(props.accounts, account.type)}
          defaultValue={account.parent_id ?? ""}
        />
      )}
      <label className="tick">
        <input type="checkbox" name="active" defaultChecked={account.active} />
        {m.chart.active}
      </label>
    </FormDialog>
  );
}

// One account, line by line

export function AccountPage({ accountId }: { accountId: string }) {
  const years = useYears();
  if (years.isPending) return <Loading />;
  if (years.isError) return <Failure error={years.error} />;
  const year = yearOf(years.data.items, today());
  return year ? <AccountLedger accountId={accountId} first={year.starts_on} last={year.ends_on} /> : <NotStarted />;
}

function AccountLedger({ accountId, first, last }: { accountId: string; first: string; last: string }) {
  const societyId = useSocietyId();
  const funds = useFunds().data?.items ?? [];
  const [range, setRange] = useState({ since: first, until: last, fund: "", part: "" });
  const query = usePages<Schemas["LedgerLineView"]>(
    ["books", "ledger", accountId, range],
    (cursor) => (api, path) =>
      api.GET(`${S}/accounts/{account_id}/ledger`, {
        params: {
          path: { ...path, account_id: accountId },
          query: {
            since: range.since,
            until: range.until,
            limit: 50,
            ...(range.fund ? { fund_id: range.fund } : {}),
            ...(range.part ? { sub_ledger_id: range.part } : {}),
            ...(cursor ? { cursor } : {}),
          },
        },
      }),
  );
  const accounts = useAccounts();
  const account = accounts.data?.items.find((one) => one.id === accountId);
  const parts = useRead(
    ["books", "parts", accountId, range.until],
    (api, path) =>
      api.GET(`${S}/accounts/{account_id}/sub-ledgers`, {
        params: { path: { ...path, account_id: accountId }, query: { as_of: range.until } },
      }),
    Boolean(account?.control),
  );
  const page = query.data?.pages[0] as Schemas["AccountLedgerView"] | undefined;
  const part = parts.data?.items.find((one) => one.id === range.part);
  return (
    <>
      <Link to="/s/$societyId/accounts" params={{ societyId }} className="back">
        {m.chart.title}
      </Link>
      <h1>
        {account?.code} {account?.name}
      </h1>
      <form
        className="range"
        onSubmit={(event) => {
          event.preventDefault();
          const values = new FormData(event.currentTarget);
          setRange({
            ...range,
            since: required(values, "since"),
            until: required(values, "until"),
            fund: required(values, "fund"),
          });
        }}
      >
        <Text name="since" label={m.ledger.from} type="date" required defaultValue={range.since} />
        <Text name="until" label={m.ledger.to} type="date" required defaultValue={range.until} />
        <Pick
          name="fund"
          label={m.ledger.fund}
          options={{ "": m.ledger.allFunds, ...Object.fromEntries(funds.map((fund) => [fund.id, fund.name])) }}
        />
        <Button type="submit">{m.ledger.show}</Button>
      </form>
      {query.isError && <Failure error={query.error} />}
      {query.isPending && <Loading />}
      {account?.control && parts.data && parts.data.items.length > 0 && (
        <section className="panel">
          <h2>{m.chart.parts}</h2>
          <ul className="parts">
            {parts.data.items.map((one) => (
              <li key={one.id}>
                <button
                  type="button"
                  className="as-link"
                  aria-pressed={one.id === range.part}
                  onClick={() => setRange({ ...range, part: one.id === range.part ? "" : one.id })}
                >
                  {one.name}
                </button>
                <span className="figure"><Balance of={one.balance} /></span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {page && (
        <div className="scroll">
          <table className="figures-table">
            <caption>
              {part ? `${part.name}, ` : ""}
              {m.reports.between(formatDay(page.since), formatDay(page.until))}
            </caption>
            <thead>
              <tr>
                <th scope="col">{m.ledger.date}</th>
                <th scope="col">{m.ledger.number}</th>
                <th scope="col">{m.ledger.narration}</th>
                <th scope="col" className="figure">
                  {m.ledger.debit}
                </th>
                <th scope="col" className="figure">
                  {m.ledger.credit}
                </th>
                <th scope="col" className="figure">
                  {m.ledger.balance}
                </th>
              </tr>
            </thead>
            <tbody>
              <tr className="sum">
                <th scope="row" colSpan={5}>
                  {m.chart.opening}
                </th>
                <td className="figure"><Balance of={page.opening} /></td>
              </tr>
              {query.rows?.map((line) => (
                <tr key={line.line_id}>
                  <td className="nowrap">{formatDay(line.entry_date)}</td>
                  <td className="nowrap">
                    <Link to="/s/$societyId/entries/$entryId" params={{ societyId, entryId: line.entry_id }}>
                      {line.number}
                    </Link>
                  </td>
                  <td>
                    {line.narration}
                    <span className="quiet under">
                      {[line.sub_ledger_name, line.fund_name].filter(Boolean).join(", ")}
                    </span>
                  </td>
                  <Figure of={line.debit} blank />
                  <Figure of={line.credit} blank />
                  <td className="figure"><Balance of={line.balance} /></td>
                </tr>
              ))}
              {query.rows?.length === 0 && (
                <tr>
                  <td colSpan={6} className="quiet">
                    {m.chart.empty}
                  </td>
                </tr>
              )}
            </tbody>
            <tfoot>
              <tr className="sum">
                <th scope="row" colSpan={3}>
                  {m.chart.closing}
                </th>
                <Figure of={page.debit} />
                <Figure of={page.credit} />
                <td className="figure"><Balance of={page.closing} /></td>
              </tr>
            </tfoot>
          </table>
        </div>
      )}
      {query.hasNextPage && (
        <Button busy={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
    </>
  );
}
