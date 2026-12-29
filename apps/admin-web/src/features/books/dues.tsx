import { formatDay, formatMoney, isNothing } from "@hsp/domain";
import { Failure, Loading } from "@hsp/ui-web";
import { Link } from "@tanstack/react-router";

import { S, useRead, useSocietyId } from "../../app/api";
import { m } from "../../i18n";
import { Figure, useFunds } from "./shared";

export function DuesPage() {
  const societyId = useSocietyId();
  const query = useRead(["dues"], (api, path) => api.GET(`${S}/receivable-accounts`, { params: { path } }));
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const { items, owed, advance } = query.data;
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
            <table className="figures-table">
              <thead>
                <tr>
                  <th scope="col">{m.opening.flat}</th>
                  <th scope="col">{m.dues.owner}</th>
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
                    <th scope="row">
                      <Link to="/s/$societyId/dues/$accountId" params={{ societyId, accountId: account.id }}>
                        {account.flat ?? account.party_name}
                      </Link>
                    </th>
                    <td>{account.party_name}</td>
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
  const funds = new Map(useFunds().data?.items.map((fund) => [fund.id, fund.name]));
  const query = useRead(["dues", accountId], (api, path) =>
    api.GET(`${S}/receivable-accounts/{account_id}`, { params: { path: { ...path, account_id: accountId } } }),
  );
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const account = query.data;
  // The secretary sees what a flat owes, but not the funds of the books.
  const part = (kind: "principal" | "interest" | "tax", fund: string) =>
    [m.dues.component[kind], funds.get(fund)].filter(Boolean).join(", ");
  return (
    <>
      <Link to="/s/$societyId/dues" params={{ societyId }} className="back">
        {m.dues.title}
      </Link>
      <h1>{[account.flat, account.party_name].filter(Boolean).join(", ")}</h1>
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
        <h2>{m.dues.bills}</h2>
        {account.open_items.length === 0 && <p>{m.dues.nothing}</p>}
        {account.open_items.map((item) => (
          <div className="entry" key={item.id}>
            <ul className="rows">
              <li>
                <strong>{item.reference ?? m.dues.broughtOver}</strong>
                <strong>{formatMoney(item.total)}</strong>
                <span className="quiet">
                  {m.dues.dueOn(formatDay(item.due_on))}
                  {item.original_due_on !== item.due_on && `. ${m.dues.moved(formatDay(item.original_due_on))}`}
                </span>
              </li>
              {item.components.map((one) => (
                <li key={`${one.kind}-${one.fund_id}`}>
                  <span>{part(one.kind, one.fund_id)}</span>
                  <span>{formatMoney(one.amount)}</span>
                </li>
              ))}
            </ul>
            {!item.interest_known && <p className="quiet">{m.dues.interestUnknown}</p>}
          </div>
        ))}
      </section>
      {account.advances.length > 0 && (
        <section className="panel">
          <h2>{m.dues.advance}</h2>
          <ul className="rows">
            {account.advances.map((one) => (
              <li key={one.id}>
                <span>{[one.reference ?? m.dues.broughtOver, funds.get(one.fund_id)].filter(Boolean).join(", ")}</span>
                <strong>{formatMoney(one.amount)}</strong>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}
