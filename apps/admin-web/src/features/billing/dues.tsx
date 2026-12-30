import type { Schemas } from "@hsp/api-client";
import { formatDay, formatMoney, isNothing, today } from "@hsp/domain";
import { Badge, Button, Failure, Loading } from "@hsp/ui-web";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { S, useMay, usePages, useRead, useSocietyId } from "../../app/api";
import { m } from "../../i18n";
import { Figure, useFunds } from "../books/shared";
import { BILL_TONES } from "./bill";
import { CorrectionDialog } from "./corrections";
import { monthAfter, useReceivables } from "./shared";

export function DuesPage() {
  const societyId = useSocietyId();
  const query = useReceivables();
  const as_of = today();
  const ageing = useRead(["dues", "ageing", as_of], (api, path) =>
    api.GET(`${S}/dues-ageing`, { params: { path, query: { as_of } } }),
  );
  const failed = query.error ?? ageing.error;
  if (failed) return <Failure error={failed} retry={() => void Promise.all([query.refetch(), ageing.refetch()])} />;
  if (!query.data || !ageing.data) return <Loading />;
  const { items, owed, advance } = query.data;
  const ages = new Map(ageing.data.rows.map((row) => [row.account_id, row.amounts]));
  return (
    <>
      <h1>{m.dues.title}</h1>
      {items.length === 0 ? (
        <div className="empty">
          <h2>{m.dues.empty}</h2>
          <p>{m.dues.emptyHelp}</p>
        </div>
      ) : (
        <>
          <p className="lead">{m.dues.lead}</p>
          <div className="scroll">
            <table className="figures-table close">
              <thead>
                <tr>
                  <th scope="col">{m.opening.flat}</th>
                  <th scope="col">{m.dues.owner}</th>
                  {m.dues.ages.map((age) => (
                    <th scope="col" className="figure" key={age}>
                      {age}
                    </th>
                  ))}
                  <th scope="col" className="figure">
                    {m.dues.owed}
                  </th>
                  <th scope="col" className="figure">
                    {m.dues.advance}
                  </th>
                </tr>
              </thead>
              <tbody>
                {items.map((account) => (
                  <tr key={account.id}>
                    <th scope="row" className="nowrap">
                      <Link to="/s/$societyId/dues/$accountId" params={{ societyId, accountId: account.id }}>
                        {account.flat ?? account.party_name}
                      </Link>
                    </th>
                    <td>
                      {account.party_name}
                      {account.closed_to_bills_on && <span className="quiet under">{m.dues.former}</span>}
                    </td>
                    {m.dues.ages.map((age, place) => (
                      <Figure key={age} of={ages.get(account.id)?.[place] ?? "0.00"} blank />
                    ))}
                    <Figure of={account.owed} blank />
                    <Figure of={account.advance} blank />
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr className="sum last">
                  <th scope="row" colSpan={2}>
                    {m.dues.total}
                  </th>
                  {ageing.data.totals.map((total, place) => (
                    <Figure key={place} of={total} />
                  ))}
                  <Figure of={owed} />
                  <Figure of={advance} />
                </tr>
              </tfoot>
            </table>
          </div>
        </>
      )}
    </>
  );
}

export function FlatDuesPage({ accountId }: { accountId: string }) {
  const societyId = useSocietyId();
  const mayCorrect = useMay("billing.adjustment.prepare");
  const [correcting, setCorrecting] = useState(false);
  const funds = new Map(useFunds().data?.items.map((fund) => [fund.id, fund.name]));
  const query = useRead(["dues", accountId], (api, path) =>
    api.GET(`${S}/receivable-accounts/{account_id}`, { params: { path: { ...path, account_id: accountId } } }),
  );
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const account = query.data;
  // The secretary sees what a flat owes, but not the funds of the books.
  const partName = (part: Schemas["ComponentView"]) =>
    part.charge ?? [m.dues.component[part.kind], funds.get(part.fund_id)].filter(Boolean).join(", ");
  return (
    <>
      <Link to="/s/$societyId/dues" params={{ societyId }} className="back">
        {m.dues.title}
      </Link>
      <div className="page-head">
        <h1>{[account.flat, account.party_name].filter(Boolean).join(", ")}</h1>
        {mayCorrect && <Button onClick={() => setCorrecting(true)}>{m.corrections.ask}</Button>}
      </div>
      {account.closed_to_bills_on && <p className="notice warn">{m.dues.former}</p>}
      <dl className="figures of-money">
        <div>
          <dt>{m.dues.owed}</dt>
          <dd>{formatMoney(account.owed)}</dd>
        </div>
        {!isNothing(account.advance) && (
          <div>
            <dt>{m.dues.advance}</dt>
            <dd>{formatMoney(account.advance)}</dd>
          </div>
        )}
      </dl>
      <section className="panel">
        <h2>{m.dues.unpaid}</h2>
        {account.open_items.length === 0 && <p>{m.dues.nothing}</p>}
        {account.open_items.map((item) => (
          <div className="entry" key={item.id}>
            <ul className="rows">
              <li>
                <strong>
                  {item.source === "invoice" ? (
                    <Link to="/s/$societyId/bills/$invoiceId" params={{ societyId, invoiceId: item.source_id }}>
                      {item.reference}
                    </Link>
                  ) : (
                    (item.reference ?? m.dues.broughtOver)
                  )}
                </strong>
                <strong>{formatMoney(item.unpaid)}</strong>
                <span className="quiet">
                  {m.dues.dueOn(formatDay(item.due_on))}
                  {item.original_due_on !== item.due_on && `. ${m.dues.moved(formatDay(item.original_due_on))}`}
                </span>
              </li>
            </ul>
            <details>
              <summary>{m.chart.parts}</summary>
              <ul className="rows">
                {item.components
                  .filter((one) => !isNothing(one.unpaid))
                  .map((one) => (
                    <li key={one.id}>
                      <span>{partName(one)}</span>
                      <span>
                        {formatMoney(one.unpaid)}
                        {one.unpaid !== one.amount && <span className="quiet"> {m.dues.partLeft(formatMoney(one.amount))}</span>}
                      </span>
                    </li>
                  ))}
              </ul>
            </details>
            {!item.interest_known && <p className="quiet">{m.dues.interestUnknown}</p>}
          </div>
        ))}
      </section>
      {account.advances.some((one) => !isNothing(one.left)) && (
        <section className="panel">
          <h2>{m.dues.advance}</h2>
          <ul className="rows">
            {account.advances
              .filter((one) => !isNothing(one.left))
              .map((one) => (
                <li key={one.id}>
                  <span>
                    {[one.reference ?? m.dues.broughtOver, funds.get(one.fund_id)].filter(Boolean).join(", ")}
                  </span>
                  <strong>{formatMoney(one.left)}</strong>
                </li>
              ))}
          </ul>
        </section>
      )}
      <Statement accountId={accountId} />
      <Bills accountId={accountId} />
      {correcting && <CorrectionDialog account={account} partName={partName} close={() => setCorrecting(false)} />}
    </>
  );
}

function Bills({ accountId }: { accountId: string }) {
  const societyId = useSocietyId();
  const query = usePages(["billing", "invoices", accountId], (cursor) => (api, path) =>
    api.GET(`${S}/invoices`, {
      params: { path, query: { account_id: accountId, limit: 12, ...(cursor ? { cursor } : {}) } },
    }),
  );
  if (query.isError) return <Failure error={query.error} />;
  if (!query.rows) return <Loading />;
  return (
    <section className="panel">
      <h2>{m.dues.allBills}</h2>
      {query.rows.length === 0 && <p className="quiet">{m.dues.noBills}</p>}
      <ul className="rows">
        {query.rows.map((bill) => (
          <li key={bill.id}>
            <span>
              <Link to="/s/$societyId/bills/$invoiceId" params={{ societyId, invoiceId: bill.id }}>
                {bill.number}
              </Link>{" "}
              <Badge tone={BILL_TONES[bill.state]}>{m.billState[bill.state]}</Badge>
            </span>
            <strong>{formatMoney(bill.total)}</strong>
            <span className="quiet">{m.dues.dueOn(formatDay(bill.due_on))}</span>
          </li>
        ))}
      </ul>
      {query.hasNextPage && (
        <Button busy={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
    </section>
  );
}

type Row = Schemas["StatementRowView"];

/** The page that shows where a row of the statement comes from. Some have none. */
function Source({ row }: { row: Row }) {
  const societyId = useSocietyId();
  const text = [m.statementRow[row.kind], row.reference].filter(Boolean).join(" ");
  if (row.kind === "invoice")
    return (
      <Link to="/s/$societyId/bills/$invoiceId" params={{ societyId, invoiceId: row.source_id }}>
        {text}
      </Link>
    );
  if (row.kind === "credit_note" || row.kind === "debit_note")
    return (
      <Link to="/s/$societyId/notes/$noteId" params={{ societyId, noteId: row.source_id }}>
        {text}
      </Link>
    );
  return text;
}

function Statement({ accountId }: { accountId: string }) {
  const [asked, setAsked] = useState(() => ({ start: monthAfter(today(), -11), end: today() }));
  const query = useRead(["dues", accountId, "statement", asked], (api, path) =>
    api.GET(`${S}/receivable-accounts/{account_id}/statement`, {
      params: { path: { ...path, account_id: accountId }, query: asked },
    }),
  );
  return (
    <section className="panel">
      <h2>{m.dues.statement}</h2>
      <p className="quiet">{m.dues.statementLead}</p>
      <form
        className="range"
        onSubmit={(event) => {
          event.preventDefault();
          const values = new FormData(event.currentTarget);
          setAsked({ start: String(values.get("start")), end: String(values.get("end")) });
        }}
      >
        <label className="field">
          {m.ledger.from}
          <input type="date" name="start" required defaultValue={asked.start} />
        </label>
        <label className="field">
          {m.ledger.to}
          <input type="date" name="end" required defaultValue={asked.end} />
        </label>
        <Button type="submit">{m.ledger.show}</Button>
      </form>
      {query.isError && <Failure error={query.error} />}
      {query.isPending && <Loading />}
      {query.data && (
        <div className="scroll">
          <table className="figures-table">
            <thead>
              <tr>
                <th scope="col">{m.ledger.date}</th>
                <th scope="col">{m.dues.row}</th>
                <th scope="col" className="figure">
                  {m.dues.added}
                </th>
                <th scope="col" className="figure">
                  {m.dues.taken}
                </th>
                <th scope="col" className="figure">
                  {m.dues.balance}
                </th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td className="nowrap">{formatDay(query.data.start)}</td>
                <th scope="row">{m.dues.opening}</th>
                <td />
                <td />
                <Figure of={query.data.opening} />
              </tr>
              {query.data.rows.map((row, place) => (
                <tr key={place}>
                  <td className="nowrap">{formatDay(row.on)}</td>
                  <th scope="row">
                    <Source row={row} />
                  </th>
                  <Figure of={row.amount.startsWith("-") ? "0.00" : row.amount} blank />
                  <Figure of={row.amount.startsWith("-") ? row.amount.slice(1) : "0.00"} blank />
                  <Figure of={row.balance} />
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr className="sum last">
                <td className="nowrap">{formatDay(query.data.end)}</td>
                <th scope="row">{m.dues.closing}</th>
                <td />
                <td />
                <Figure of={query.data.closing} />
              </tr>
            </tfoot>
          </table>
        </div>
      )}
    </section>
  );
}
