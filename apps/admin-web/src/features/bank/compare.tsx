import type { Schemas } from "@hsp/api-client";
import { fieldErrors, formatDay, isNothing } from "@hsp/domain";
import { Button, Failure, Loading } from "@hsp/ui-web";
import { Link, useNavigate } from "@tanstack/react-router";
import { type ReactNode, useState } from "react";

import { S, useChange, useMay, useMySocieties, useRead, useSocietyId } from "../../app/api";
import { entry, FormDialog, FormErrors, ReasonDialog, Text } from "../../app/form";
import { m } from "../../i18n";
import { Amount, Figure } from "../books/shared";
import { type BankAccount, StatusBadge, useBankAccount } from "./shared";

type Figures = Schemas["BankFiguresView"];
type Comparison = Schemas["ReconciliationView"];

/** The end of the last month that the statements cover completely, or their last day. */
export function usualDay(account: Pick<BankAccount, "since" | "until" | "reconciled_until">): string {
  const until = account.until ?? "";
  const [year = 0, month = 1, day] = until.split("-").map(Number);
  // The last day of a month is day 0 of the next one.
  const last = (ofMonth: number) => new Date(Date.UTC(year, ofMonth, 0)).toISOString().slice(0, 10);
  if (day === Number(last(month).slice(8))) return until;
  const before = last(month - 1);
  return before >= (account.since ?? "") && before > (account.reconciled_until ?? "") ? before : until;
}

export function ComparePage({ accountId }: { accountId: string }) {
  const account = useBankAccount(accountId);
  if (account.isPending) return <Loading />;
  if (account.isError) return <Failure error={account.error} />;
  return <Compare account={account.data} />;
}

function Compare({ account }: { account: BankAccount }) {
  const societyId = useSocietyId();
  const navigate = useNavigate();
  const mayPrepare = useMay("payments.reconciliation.prepare");
  const [day, setDay] = useState(() => usualDay(account));
  const path = { society_id: societyId, account_id: account.id! };
  const query = useRead(
    ["bank", "figures", account.id, day],
    (api) => api.GET(`${S}/bank-accounts/{account_id}/reconciliation`, { params: { path, query: { as_of: day } } }),
    Boolean(day),
  );
  const save = useChange<Comparison, string | null>(
    (note) => (api) => api.POST(`${S}/bank-accounts/{account_id}/reconciliations`, { params: { path }, body: { as_of: day, note } }),
    (row) => void navigate({ to: "/s/$societyId/bank/comparisons/$comparisonId", params: { societyId, comparisonId: row.id } }),
  );
  const fresh = !account.reconciled_until || day > account.reconciled_until;
  return (
    <>
      <Link to="/s/$societyId/bank/$accountId" params={{ societyId, accountId: account.id! }} className="back">
        {account.name}
      </Link>
      <h1 className="no-print">{m.bankCompare.choose}</h1>
      <div className="range">
        <Text
          name="as_of"
          label={m.bankCompare.day}
          type="date"
          value={day}
          min={account.since ?? undefined}
          max={account.until ?? undefined}
          onChange={(event) => {
            save.reset();
            setDay(event.target.value);
          }}
        />
        <Button onClick={() => window.print()}>{m.ledger.print}</Button>
      </div>
      <p className="quiet no-print">{m.bankCompare.dayHelp}</p>
      {query.isPending && day && <Loading />}
      {query.isError && <Failure error={query.error} />}
      {query.data && (
        <>
          <Sheet account={account} figures={query.data} />
          {mayPrepare && account.waiting && (
            <p className="notice warn spaced no-print">
              {m.bank.waiting}{" "}
              <Link to="/s/$societyId/bank/comparisons/$comparisonId" params={{ societyId, comparisonId: account.waiting }}>
                {m.bank.waitingLink}
              </Link>
            </p>
          )}
          {mayPrepare && account.started === false && (
            <p className="notice warn spaced no-print">
              {m.bank.startNeeded}{" "}
              <Link to="/s/$societyId/bank/$accountId/start" params={{ societyId, accountId: account.id! }}>
                {m.bank.startLink}
              </Link>
            </p>
          )}
          {mayPrepare && fresh && !account.waiting && account.started && isNothing(query.data.difference) && (
            <form
              className="panel spaced no-print"
              onSubmit={(event) => {
                event.preventDefault();
                save.mutate(entry(new FormData(event.currentTarget), "note"));
              }}
            >
              <FormErrors value={fieldErrors(save.error)}>
                <Text
                  name="note"
                  label={query.data.unexplained ? m.bankCompare.note : m.bankCompare.noteFree}
                  required={query.data.unexplained > 0}
                  minLength={3}
                  maxLength={500}
                />
              </FormErrors>
              {save.isError && <Failure error={save.error} />}
              <Button type="submit" look="main" busy={save.isPending}>
                {m.bankCompare.handIn}
              </Button>
            </form>
          )}
        </>
      )}
    </>
  );
}

const PARTS = ["not_received", "not_paid", "only_in", "only_out"] as const;

/** From the balance in the books to the balance at the bank, as an auditor expects it. */
function Sheet({ account, figures, children }: { account: BankAccount | undefined; figures: Figures; children?: ReactNode }) {
  const societyId = useSocietyId();
  const society = useMySocieties().data?.items.find((one) => one.society_id === societyId)?.name;
  return (
    <article className="statement">
      <header>
        <p>{society}</p>
        <h2>{m.bankCompare.title}</h2>
        <p>{[account?.name, account?.bank_name && m.bankCompare.of(account.bank_name, account.number_end ?? "")].filter(Boolean).join(" · ")}</p>
        <p>{m.bankCompare.asOf(formatDay(figures.as_of))}</p>
      </header>
      <table className="figures-table">
        <tbody>
          <tr className="sum">
            <th scope="row" colSpan={3}>
              {m.bankCompare.books}
            </th>
            <Figure of={figures.book_balance} />
          </tr>
          {PARTS.map((name) => (
            <Part key={name} title={m.bankCompare[name]} part={figures[name]} />
          ))}
          {!isNothing(figures.difference) && (
            <tr className="off">
              <th scope="row" colSpan={3}>
                {m.bankCompare.difference}
              </th>
              <Figure of={figures.difference} />
            </tr>
          )}
          <tr className="sum last">
            <th scope="row" colSpan={3}>
              {m.bankCompare.bank}
            </th>
            <Figure of={figures.bank_balance} />
          </tr>
        </tbody>
      </table>
      {figures.unexplained > 0 && <p>{m.bankCompare.unexplained(figures.unexplained)}</p>}
      {children}
    </article>
  );
}

function Part({ title, part }: { title: string; part: Schemas["PartView"] }) {
  return (
    <>
      <tr className="part">
        <th scope="row" colSpan={3}>
          {title}
        </th>
        <Figure of={part.total} />
      </tr>
      {part.rows.map((row, place) => (
        <tr key={place} className="detail">
          <td className="nowrap">{formatDay(row.on)}</td>
          <td>
            {row.who ?? row.text}
            <span className="quiet under">{[row.who && row.text, row.reference].filter(Boolean).join(" · ")}</span>
          </td>
          <td className="figure">
            <Amount of={row.amount} />
          </td>
          <td />
        </tr>
      ))}
    </>
  );
}

type Step = "complete" | "return" | "reopen" | "withdraw";

export function ComparisonPage({ comparisonId }: { comparisonId: string }) {
  const societyId = useSocietyId();
  const mayPrepare = useMay("payments.reconciliation.prepare");
  const mayComplete = useMay("payments.reconciliation.complete");
  const [step, setStep] = useState<Step | null>(null);
  const path = { society_id: societyId, reconciliation_id: comparisonId };
  const query = useRead(["bank", "comparison", comparisonId], (api) =>
    api.GET(`${S}/reconciliations/{reconciliation_id}`, { params: { path } }),
  );
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const row = query.data;
  const open = row.status === "submitted";
  const close = () => setStep(null);
  return (
    <>
      <Back accountId={row.bank_account_id} />
      <div className="page-head no-print">
        <h1>{formatDay(row.as_of)}</h1>
        <span className="row-actions">
          <StatusBadge status={row.status} />
          <Button onClick={() => window.print()}>{m.ledger.print}</Button>
        </span>
      </div>
      {row.reason && <p className="notice warn">{row.reason}</p>}
      {row.books_changed && row.status === "completed" && <p className="notice warn">{m.bankCompare.changed}</p>}
      <OfAccount accountId={row.bank_account_id} row={row} />
      <div className="actions no-print">
        {open && mayComplete && !row.prepared_by_me && (
          <>
            <Button look="main" onClick={() => setStep("complete")}>
              {m.bankCompare.complete}
            </Button>
            <Button onClick={() => setStep("return")}>{m.bankCompare.sendBack}</Button>
          </>
        )}
        {open && mayPrepare && <Button onClick={() => setStep("withdraw")}>{m.bankCompare.takeBack}</Button>}
        {row.status === "completed" && mayComplete && <Button onClick={() => setStep("reopen")}>{m.bankCompare.reopen}</Button>}
      </div>
      {open && mayComplete && row.prepared_by_me && <p className="quiet">{m.bankCompare.needsOther}</p>}
      {(step === "complete" || step === "withdraw") && (
        <FormDialog<Comparison>
          title={step === "complete" ? m.bankCompare.complete : m.bankCompare.takeBack}
          submit={step === "complete" ? m.bankCompare.complete : m.bankCompare.takeBack}
          close={close}
          send={() => (api) => api.POST(`${S}/reconciliations/{reconciliation_id}/${step}`, { params: { path } })}
        >
          <p>{step === "complete" ? m.bankCompare.completeHelp : m.bankCompare.asOf(formatDay(row.as_of))}</p>
        </FormDialog>
      )}
      {(step === "return" || step === "reopen") && (
        <ReasonDialog<Comparison>
          title={step === "return" ? m.bankCompare.sendBack : m.bankCompare.reopen}
          submit={step === "return" ? m.bankCompare.sendBack : m.bankCompare.reopen}
          help={step === "return" ? m.bankCompare.sendBackHelp : m.bankCompare.reopenHelp}
          close={close}
          send={(reason) => (api) => api.POST(`${S}/reconciliations/{reconciliation_id}/${step}`, { params: { path }, body: { reason } })}
        />
      )}
    </>
  );
}

function Back({ accountId }: { accountId: string }) {
  const societyId = useSocietyId();
  return (
    <Link to="/s/$societyId/bank/$accountId" params={{ societyId, accountId }} search={{ show: "done" }} className="back">
      {m.bank.tabs.done}
    </Link>
  );
}

function OfAccount({ accountId, row }: { accountId: string; row: Comparison }) {
  return (
    <Sheet account={useBankAccount(accountId).data} figures={row.figures}>
      {row.note && <p>{row.note}</p>}
      <p className="quiet">
        {row.prepared_by_me ? m.bank.preparedByMe : m.bank.preparedBy(row.prepared_by)}, {formatDay(row.prepared_at)}
        {row.completed_at && ` · ${m.bank.completedBy(row.completed_by)}, ${formatDay(row.completed_at)}`}
      </p>
    </Sheet>
  );
}
