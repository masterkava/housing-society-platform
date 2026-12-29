import type { Schemas } from "@hsp/api-client";
import { formatDay, formatInstant, isNothing, today } from "@hsp/domain";
import { Button, Failure, Loading } from "@hsp/ui-web";
import { Link, useNavigate } from "@tanstack/react-router";
import type { ReactNode } from "react";

import { type Call, S, useMySocieties, useRead, useSocietyId } from "../../app/api";
import { Pick, required, Text } from "../../app/form";
import { m } from "../../i18n";
import { Figure, NotStarted, useFunds, useYears, yearOf } from "./shared";

export const KINDS = ["income", "sheet", "money", "funds", "trial"] as const;
type Kind = (typeof KINDS)[number];

export interface ReportSearch {
  kind?: Kind;
  since?: string;
  until?: string;
  fund?: string;
  /** "no" leaves the auditor's adjustments out of the trial balance. */
  adjustments?: "no";
}

const DAY = /^\d{4}-\d{2}-\d{2}$/;
const UUID = /^[0-9a-f-]{36}$/;

/** The address holds the choice, so that a statement can be bookmarked and sent to a colleague. */
export function reportSearch(search: Record<string, unknown>): ReportSearch {
  const text = (name: string, form: RegExp) => {
    const value = search[name];
    return typeof value === "string" && form.test(value) ? { [name]: value } : {};
  };
  return {
    ...(KINDS.includes(search.kind as Kind) ? { kind: search.kind as Kind } : {}),
    ...text("since", DAY),
    ...text("until", DAY),
    ...text("fund", UUID),
    ...(search.adjustments === "no" ? { adjustments: "no" as const } : {}),
  };
}

interface Chosen {
  since: string;
  until: string;
  fund: string;
  adjustments: boolean;
}

export function ReportsPage({ search }: { search: ReportSearch }) {
  const societyId = useSocietyId();
  const navigate = useNavigate();
  const years = useYears();
  const funds = useFunds().data?.items ?? [];
  if (years.isPending) return <Loading />;
  if (years.isError) return <Failure error={years.error} />;
  const now = today();
  const year = yearOf(years.data.items, search.until ?? now);
  if (!year)
    return (
      <>
        <h1>{m.reports.title}</h1>
        <NotStarted />
      </>
    );
  const kind = search.kind ?? "income";
  const chosen: Chosen = {
    since: search.since ?? year.starts_on,
    until: search.until ?? (year.starts_on <= now && now <= year.ends_on ? now : year.ends_on),
    fund: search.fund ?? "",
    adjustments: search.adjustments !== "no",
  };
  const ranged = kind === "income" || kind === "money" || kind === "funds";
  const ofFund = kind === "income" || kind === "trial";
  const Shown = PARTS[kind];
  return (
    <>
      <div className="page-head">
        <h1 className="no-print">{m.reports.title}</h1>
        <Button onClick={() => window.print()}>{m.ledger.print}</Button>
      </div>
      <nav className="tabs" aria-label={m.reports.title}>
        {KINDS.map((one) => (
          <Link
            key={one}
            to="/s/$societyId/reports"
            params={{ societyId }}
            search={{ ...search, kind: one }}
            aria-current={one === kind ? "page" : undefined}
          >
            {m.reports.kinds[one]}
          </Link>
        ))}
      </nav>
      <form
        key={`${kind}-${chosen.since}-${chosen.until}`}
        className="range"
        onSubmit={(event) => {
          event.preventDefault();
          const values = new FormData(event.currentTarget);
          const fund = String(values.get("fund") ?? "");
          void navigate({
            to: "/s/$societyId/reports",
            params: { societyId },
            search: {
              kind,
              until: required(values, "until"),
              ...(ranged ? { since: required(values, "since") } : {}),
              ...(fund ? { fund } : {}),
              ...(kind === "trial" && values.get("adjustments") === null ? { adjustments: "no" as const } : {}),
            },
          });
        }}
      >
        {ranged && <Text name="since" label={m.ledger.from} type="date" required defaultValue={chosen.since} />}
        <Text
          name="until"
          label={ranged ? m.ledger.to : m.ledger.asOf}
          type="date"
          required
          defaultValue={chosen.until}
        />
        {ofFund && (
          <Pick
            name="fund"
            label={m.ledger.fund}
            defaultValue={chosen.fund}
            options={{ "": m.ledger.allFunds, ...Object.fromEntries(funds.map((fund) => [fund.id, fund.name])) }}
          />
        )}
        {kind === "trial" && (
          <label className="tick">
            <input type="checkbox" name="adjustments" defaultChecked={chosen.adjustments} />
            {m.reports.adjustments}
          </label>
        )}
        <Button type="submit">{m.ledger.show}</Button>
      </form>
      <Shown {...chosen} fundName={funds.find((fund) => fund.id === chosen.fund)?.name} />
    </>
  );
}

type Props = Chosen & { fundName: string | undefined };

function Sheet<T extends { year_closed: boolean; generated_at: string }>(props: {
  kind: Kind;
  chosen: Props;
  read: Call<T>;
  on?: boolean;
  children: (statement: T) => ReactNode;
}) {
  const societyId = useSocietyId();
  const name = useMySocieties().data?.items.find((society) => society.society_id === societyId)?.name;
  const { since, until, fund, adjustments, fundName } = props.chosen;
  const query = useRead(["books", "report", props.kind, since, until, fund, adjustments], props.read);
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} />;
  return (
    <article className="statement">
      <header>
        <p>{name}</p>
        <h2>{m.reports.kinds[props.kind]}</h2>
        <p>
          {props.on
            ? m.reports.on(formatDay(until))
            : m.reports.between(formatDay(since), formatDay(until))}
          {fundName && `, ${fundName}`}
        </p>
      </header>
      {!query.data.year_closed && <p className="quiet">{m.reports.provisional}</p>}
      {props.children(query.data)}
      <p className="quiet">{m.reports.made(formatInstant(query.data.generated_at))}</p>
    </article>
  );
}

const Heads = ({ names }: { names: string[] }) => (
  <thead>
    <tr>
      <th scope="col">{m.ledger.account}</th>
      {names.map((name) => (
        <th scope="col" className="figure" key={name}>
          {name}
        </th>
      ))}
    </tr>
  </thead>
);

function AccountLink({ id, code, name }: { id: string | null; code: string | null; name: string }) {
  const societyId = useSocietyId();
  if (!id) return name;
  return (
    <Link to="/s/$societyId/accounts/$accountId" params={{ societyId, accountId: id }}>
      {code} {name}
    </Link>
  );
}

/** One side of a statement: its headings, their accounts, and the total of the side. */
function Side(props: { title: string; sections: Schemas["StatementSection"][]; before?: boolean }) {
  const { before = true } = props;
  const columns = before ? 3 : 2;
  return (
    <>
      <tbody>
        <tr className="side">
          <th scope="rowgroup" colSpan={columns}>
            {props.title}
          </th>
        </tr>
      </tbody>
      {props.sections.map((section) => (
        <tbody key={section.name}>
          {section.rows.map((row, place) => (
            <tr key={row.account_id ?? place}>
              <td>
                <AccountLink id={row.account_id} code={row.code} name={row.name} />
              </td>
              <Figure of={row.amount} />
              {before && <Figure of={row.previous} />}
            </tr>
          ))}
          <tr className="part">
            <th scope="row">{section.name}</th>
            <Figure of={section.amount} />
            {before && <Figure of={section.previous} />}
          </tr>
        </tbody>
      ))}
    </>
  );
}

function Sum({ title, of, last = false }: { title: string; of: { amount: string; previous?: string }; last?: boolean }) {
  return (
    <tbody>
      <tr className={last ? "sum last" : "sum"}>
        <th scope="row">{title}</th>
        <Figure of={of.amount} />
        {of.previous !== undefined && <Figure of={of.previous} />}
      </tr>
    </tbody>
  );
}

const optionalFund = (fund: string) => (fund ? { fund_id: fund } : {});

function Income(chosen: Props) {
  const { since, until, fund } = chosen;
  return (
    <Sheet
      kind="income"
      chosen={chosen}
      read={(api, path) =>
        api.GET(`${S}/reports/income-expenditure`, {
          params: { path, query: { since, until, ...optionalFund(fund) } },
        })
      }
    >
      {(found) => (
        <table className="figures-table">
          <Heads names={[m.reports.now, m.reports.before]} />
          <Side title={m.reports.income} sections={found.income} />
          <Sum title={m.reports.totalIncome} of={found.total_income} />
          <Side title={m.reports.expenses} sections={found.expenses} />
          <Sum title={m.reports.totalExpenses} of={found.total_expenses} />
          <Sum
            title={found.surplus.amount.startsWith("-") ? m.reports.deficit : m.reports.surplus}
            of={found.surplus}
            last
          />
        </table>
      )}
    </Sheet>
  );
}

function BalanceSheet(chosen: Props) {
  return (
    <Sheet
      kind="sheet"
      on
      chosen={chosen}
      read={(api, path) =>
        api.GET(`${S}/reports/balance-sheet`, { params: { path, query: { as_of: chosen.until } } })
      }
    >
      {(found) => (
        <table className="figures-table">
          <Heads names={[m.reports.now, m.reports.before]} />
          <Side title={m.reports.funds} sections={found.funds} />
          <Sum title={m.reports.surplusEarlier} of={found.surplus_earlier} />
          <Sum title={m.reports.surplusYear} of={found.surplus_this_year} />
          <Side title={m.reports.liabilities} sections={found.liabilities} />
          <Sum title={m.reports.totalOther} of={found.total_liabilities_and_funds} last />
          <Side title={m.reports.assets} sections={found.assets} />
          <Sum title={m.reports.totalAssets} of={found.total_assets} last />
        </table>
      )}
    </Sheet>
  );
}

function ReceiptsPayments(chosen: Props) {
  const { since, until } = chosen;
  return (
    <Sheet
      kind="money"
      chosen={chosen}
      read={(api, path) => api.GET(`${S}/reports/receipts-payments`, { params: { path, query: { since, until } } })}
    >
      {(found) => (
        <table className="figures-table">
          <Heads names={[m.reports.now]} />
          <MoneyRows title={m.reports.openingMoney} rows={found.money} of="opening" total={found.opening} />
          <Side title={m.reports.receipts} sections={found.receipts} before={false} />
          <Sum title={m.reports.totalReceipts} of={{ amount: found.total_receipts }} />
          <Side title={m.reports.payments} sections={found.payments} before={false} />
          <Sum title={m.reports.totalPayments} of={{ amount: found.total_payments }} />
          <MoneyRows title={m.reports.closingMoney} rows={found.money} of="closing" total={found.closing} last />
        </table>
      )}
    </Sheet>
  );
}

function MoneyRows(props: {
  title: string;
  rows: Schemas["MoneyAccountRow"][];
  of: "opening" | "closing";
  total: string;
  last?: boolean;
}) {
  return (
    <tbody>
      {props.rows.map((row) => (
        <tr key={row.account_id}>
          <td>
            <AccountLink id={row.account_id} code={row.code} name={row.name} />
          </td>
          <Figure of={row[props.of]} />
        </tr>
      ))}
      <tr className={props.last ? "sum last" : "sum"}>
        <th scope="row">{props.title}</th>
        <Figure of={props.total} />
      </tr>
    </tbody>
  );
}

const MOVES = ["opening", "added", "used", "closing"] as const;
const PLACES = ["in_bank", "invested", "owed_by_members", "owed_by_other_funds", "elsewhere", "closing"] as const;

function FundTable(props: {
  found: Schemas["FundStatementView"];
  columns: readonly (keyof Schemas["FundFigures"])[];
  caption?: string;
}) {
  const { found, columns } = props;
  return (
    <div className="scroll">
      <table className="figures-table">
        {props.caption && <caption>{props.caption}</caption>}
        <thead>
          <tr>
            <th scope="col">{m.ledger.fund}</th>
            {columns.map((column) => (
              <th scope="col" className="figure" key={column}>
                {m.reports.fund[column]}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {found.rows.map((row) => (
            <tr key={row.fund_id}>
              <th scope="row">{row.name}</th>
              {columns.map((column) => (
                <Figure key={column} of={row[column]} />
              ))}
            </tr>
          ))}
          {found.total && (
            <tr className="sum last">
              <th scope="row">{m.ledger.total}</th>
              {columns.map((column) => (
                <Figure key={column} of={found.total![column]} />
              ))}
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

function FundReport(chosen: Props) {
  const { since, until } = chosen;
  return (
    <Sheet
      kind="funds"
      chosen={chosen}
      read={(api, path) => api.GET(`${S}/reports/funds`, { params: { path, query: { since, until } } })}
    >
      {(found) => (
        <>
          <FundTable found={found} columns={MOVES} />
          <FundTable found={found} columns={PLACES} caption={m.reports.fund.where} />
        </>
      )}
    </Sheet>
  );
}

function TrialBalance(chosen: Props) {
  const { until, fund, adjustments } = chosen;
  return (
    <Sheet
      kind="trial"
      on
      chosen={chosen}
      read={(api, path) =>
        api.GET(`${S}/reports/trial-balance`, {
          params: { path, query: { as_of: until, adjustments, ...optionalFund(fund) } },
        })
      }
    >
      {(found) => (
        <table className="figures-table">
          <Heads names={[m.ledger.debit, m.ledger.credit]} />
          <tbody>
            {found.rows.map((row) => (
              <tr key={row.account_id}>
                <td>
                  <AccountLink id={row.account_id} code={row.code} name={row.name} />
                </td>
                <Figure of={row.debit} blank />
                <Figure of={row.credit} blank />
              </tr>
            ))}
            <EarlierSurplus of={found.earlier_surplus} />
            <tr className="sum last">
              <th scope="row">{m.ledger.total}</th>
              <Figure of={found.debit} />
              <Figure of={found.credit} />
            </tr>
          </tbody>
        </table>
      )}
    </Sheet>
  );
}

/** A surplus is a credit, and a deficit a debit. */
function EarlierSurplus({ of }: { of: string }) {
  if (isNothing(of)) return null;
  const deficit = of.startsWith("-");
  return (
    <tr>
      <td>{m.reports.surplusEarlier}</td>
      <Figure of={deficit ? of.slice(1) : "0.00"} blank />
      <Figure of={deficit ? "0.00" : of} blank />
    </tr>
  );
}

const PARTS: Record<Kind, (props: Props) => ReactNode> = {
  income: Income,
  sheet: BalanceSheet,
  money: ReceiptsPayments,
  funds: FundReport,
  trial: TrialBalance,
};
