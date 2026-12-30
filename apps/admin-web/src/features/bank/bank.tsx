import type { Schemas } from "@hsp/api-client";
import { formatDay, formatMoney } from "@hsp/domain";
import { Button, Failure, Loading } from "@hsp/ui-web";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { S, useMay, usePages, useSocietyId } from "../../app/api";
import { FormDialog, ReasonDialog, required, Text } from "../../app/form";
import { m } from "../../i18n";
import { Figure, NotStarted, useAccounts } from "../books/shared";
import { InBooks, Matched, ToExplain } from "./lines";
import { type BankAccount, StatusBadge, useBankAccount, useBankAccounts } from "./shared";

export function BankPage() {
  const societyId = useSocietyId();
  const mayImport = useMay("payments.statement.import");
  const query = useBankAccounts();
  const books = useAccounts();
  const [step, setStep] = useState<BankAccount | null>(null);
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const accounts = query.data.items;
  return (
    <>
      <h1>{m.bank.title}</h1>
      <p className="lead">{m.bank.lead}</p>
      {accounts.length === 0 && (books.data?.items.length === 0 ? <NotStarted /> : <p className="empty">{m.bank.none}</p>)}
      {accounts.map((account) => (
        <section className="panel" key={account.ledger_account_id} aria-label={account.name}>
          <div className="page-head">
            <div>
              <h2>{account.name}</h2>
              {account.bank_name && <span className="quiet">{m.bank.at(account.bank_name, account.number_end ?? "")}</span>}
            </div>
            {account.id ? (
              <Link className="button main" to="/s/$societyId/bank/$accountId" params={{ societyId, accountId: account.id }}>
                {m.bank.look}
                <span className="sr-only"> {account.name}</span>
              </Link>
            ) : (
              mayImport && (
                <Button look="main" onClick={() => setStep(account)}>
                  {m.bank.add}
                </Button>
              )
            )}
          </div>
          <Standing account={account} />
        </section>
      ))}
      {step && <DescribeDialog account={step} close={() => setStep(null)} />}
    </>
  );
}

/** How far the bank and the books are together. */
function Standing({ account }: { account: BankAccount }) {
  return (
    <dl className="counts">
      <div>
        <dt>{m.bank.inBooks}</dt>
        <dd>{formatMoney(account.book_balance)}</dd>
      </div>
      <div>
        <dt>{account.until ? m.bank.atBankOn(formatDay(account.until)) : m.bank.atBank}</dt>
        <dd>{account.bank_balance === null ? m.bank.noStatement : formatMoney(account.bank_balance)}</dd>
      </div>
      <div>
        <dt>{m.bank.toMatch}</dt>
        <dd>{account.lines_open}</dd>
      </div>
      <div>
        <dt>{m.bank.confirmed}</dt>
        <dd>{account.reconciled_until ? formatDay(account.reconciled_until) : m.bank.never}</dd>
      </div>
    </dl>
  );
}

function DescribeDialog({ account, close }: { account: BankAccount; close: () => void }) {
  return (
    <FormDialog<BankAccount>
      title={m.bank.addTitle(account.name)}
      close={close}
      send={(values) => (api, path) => {
        const body = { bank_name: required(values, "bank_name"), number_end: required(values, "number_end") };
        return account.id
          ? api.PUT(`${S}/bank-accounts/{account_id}`, {
              params: { path: { ...path, account_id: account.id } },
              body: { ...body, version: account.version! },
            })
          : api.POST(`${S}/bank-accounts`, {
              params: { path },
              body: { ...body, ledger_account_id: account.ledger_account_id },
            });
      }}
    >
      <Text name="bank_name" label={m.bank.bankName} required maxLength={120} defaultValue={account.bank_name ?? ""} autoFocus />
      <Text
        name="number_end"
        label={m.bank.end}
        help={m.bank.endHelp}
        required
        minLength={4}
        maxLength={4}
        pattern="[0-9A-Za-z]{4}"
        defaultValue={account.number_end ?? ""}
      />
    </FormDialog>
  );
}

const TABS = ["open", "books", "matched", "statements", "done"] as const;
export type BankTab = (typeof TABS)[number];

export const bankSearch = (search: Record<string, unknown>): { show?: BankTab } =>
  TABS.includes(search.show as BankTab) && search.show !== "open" ? { show: search.show as BankTab } : {};

export function BankAccountPage({ accountId, show = "open" }: { accountId: string; show?: BankTab | undefined }) {
  const societyId = useSocietyId();
  const mayImport = useMay("payments.statement.import");
  const mayPrepare = useMay("payments.reconciliation.prepare");
  const [changing, setChanging] = useState(false);
  const query = useBankAccount(accountId);
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const account = query.data;
  const params = { societyId, accountId };
  const counts: Partial<Record<BankTab, number>> = { open: account.lines_open, books: account.items_open };
  return (
    <>
      <Link to="/s/$societyId/bank" params={{ societyId }} className="back">
        {m.bank.title}
      </Link>
      <div className="page-head">
        <div>
          <h1>{account.name}</h1>
          <span className="quiet">
            {m.bank.at(account.bank_name ?? "", account.number_end ?? "")}{" "}
            {mayImport && (
              <button type="button" className="as-link" onClick={() => setChanging(true)}>
                {m.bank.change}
              </button>
            )}
          </span>
        </div>
        <span className="row-actions">
          {account.until && (
            <Link className="button plain" to="/s/$societyId/bank/$accountId/compare" params={params}>
              {m.bank.reconcile}
            </Link>
          )}
          {mayImport && account.until && (
            <Link className="button main" to="/s/$societyId/bank/$accountId/import" params={params}>
              {m.bank.import}
            </Link>
          )}
        </span>
      </div>
      <section className="panel">
        <Standing account={account} />
      </section>
      {account.waiting && (
        <p className="notice warn">
          {m.bank.waiting}{" "}
          <Link
            to="/s/$societyId/bank/comparisons/$comparisonId"
            params={{ societyId, comparisonId: account.waiting }}
          >
            {m.bank.waitingLink}
          </Link>
        </p>
      )}
      {account.started === false && (
        <p className="notice warn">
          {m.bank.startNeeded}{" "}
          {mayPrepare && (
            <Link to="/s/$societyId/bank/$accountId/start" params={params}>
              {m.bank.startLink}
            </Link>
          )}
        </p>
      )}
      {account.until ? (
        <>
          <nav className="tabs" aria-label={account.name}>
            {TABS.map((one) => (
              <Link
                key={one}
                to="/s/$societyId/bank/$accountId"
                params={params}
                search={one === "open" ? {} : { show: one }}
                className="tab"
                activeOptions={{ exact: true, includeSearch: true }}
                aria-current={one === show ? "page" : undefined}
              >
                {m.bank.tabs[one]}
                {(counts[one] ?? 0) > 0 && <span className="count">{counts[one]}</span>}
              </Link>
            ))}
          </nav>
          {show === "open" && <ToExplain account={account} />}
          {show === "books" && <InBooks accountId={accountId} />}
          {show === "matched" && <Matched accountId={accountId} />}
          {show === "statements" && <Statements accountId={accountId} />}
          {show === "done" && <Comparisons accountId={accountId} />}
        </>
      ) : (
        <div className="empty">
          <h2>{m.bank.noStatement}</h2>
          <p>{m.bank.firstHelp}</p>
          {mayImport && (
            <Link className="button main" to="/s/$societyId/bank/$accountId/import" params={params}>
              {m.bank.first}
            </Link>
          )}
        </div>
      )}
      {changing && <DescribeDialog account={account} close={() => setChanging(false)} />}
    </>
  );
}

function Statements({ accountId }: { accountId: string }) {
  const mayImport = useMay("payments.statement.import");
  const [removing, setRemoving] = useState<Schemas["BankStatementView"] | null>(null);
  const query = usePages(["bank", "statements", accountId], (cursor) => (api, path) =>
    api.GET(`${S}/bank-accounts/{account_id}/statements`, {
      params: { path: { ...path, account_id: accountId }, query: { limit: 50, ...(cursor ? { cursor } : {}) } },
    }),
  );
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} />;
  return (
    <>
      {query.rows && query.rows.length > 0 && (
        <div className="scroll">
          <table className="figures-table">
            <thead>
              <tr>
                <th scope="col">{m.bank.file}</th>
                <th scope="col">{m.bank.covers}</th>
                <th scope="col">{m.bank.lines}</th>
                <th scope="col" className="figure">
                  {m.bank.closing}
                </th>
                {mayImport && (
                  <th>
                    <span className="sr-only">{m.bank.removeFile}</span>
                  </th>
                )}
              </tr>
            </thead>
            <tbody>
              {query.rows.map((statement, place) => (
                <tr key={statement.id}>
                  <th scope="row">
                    {statement.file_name}
                    <span className="quiet under">{m.bank.addedBy(statement.added_by, formatDay(statement.created_at))}</span>
                  </th>
                  <td className="nowrap">
                    {formatDay(statement.from_on)} – {formatDay(statement.until_on)}
                  </td>
                  <td>{m.bank.linesNew(statement.added, statement.line_count)}</td>
                  <Figure of={statement.closing} />
                  {mayImport && (
                    <td>
                      {place === 0 && (
                        <button type="button" className="as-link" onClick={() => setRemoving(statement)}>
                          {m.bank.removeFile}
                        </button>
                      )}
                    </td>
                  )}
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
      {removing && (
        <ReasonDialog
          title={m.bank.removeTitle}
          submit={m.bank.removeFile}
          look="danger"
          help={m.bank.removeHelp}
          close={() => setRemoving(null)}
          send={(reason) => (api, path) =>
            api.POST(`${S}/bank-statements/{statement_id}/remove`, {
              params: { path: { ...path, statement_id: removing.id } },
              body: { reason },
            })
          }
        />
      )}
    </>
  );
}

function Comparisons({ accountId }: { accountId: string }) {
  const societyId = useSocietyId();
  const query = usePages(["bank", "comparisons", accountId], (cursor) => (api, path) =>
    api.GET(`${S}/bank-accounts/{account_id}/reconciliations`, {
      params: { path: { ...path, account_id: accountId }, query: { limit: 50, ...(cursor ? { cursor } : {}) } },
    }),
  );
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} />;
  if (!query.rows?.length) return <p className="quiet">{m.bank.doneNone}</p>;
  return (
    <>
      <ul className="choices dense">
        {query.rows.map((row) => (
          <li key={row.id}>
            <Link to="/s/$societyId/bank/comparisons/$comparisonId" params={{ societyId, comparisonId: row.id }}>
              <span>
                <strong>{formatDay(row.as_of)}</strong>
                <span className="quiet under">
                  {row.status === "completed"
                    ? m.bank.completedBy(row.completed_by)
                    : row.prepared_by_me
                      ? m.bank.preparedByMe
                      : m.bank.preparedBy(row.prepared_by)}
                </span>
              </span>
              <StatusBadge status={row.status} />
            </Link>
          </li>
        ))}
      </ul>
      {query.hasNextPage && (
        <Button busy={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
    </>
  );
}
