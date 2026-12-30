import type { Schemas } from "@hsp/api-client";
import { formatDay, formatMoney, today } from "@hsp/domain";
import { Button, Failure, Loading } from "@hsp/ui-web";
import { Link, useNavigate } from "@tanstack/react-router";
import { useState } from "react";

import { S, useMay, useRead, useSocietyId } from "../../app/api";
import { FormDialog, required, Text } from "../../app/form";
import { m } from "../../i18n";
import { Figure, useYears, yearOf } from "../books/shared";
import { HowToPay } from "./payments";
import { type Payment, useChoices, useKeyFor } from "./shared";

type Show = keyof typeof m.spendingReports.show;

export const spendingSearch = (search: Record<string, unknown>): { show?: Show } =>
  typeof search.show === "string" && search.show in m.spendingReports.show ? { show: search.show as Show } : {};

export function SpendingReportsPage({ show = "ageing" }: { show?: Show | undefined }) {
  const params = { societyId: useSocietyId() };
  return (
    <>
      <div className="page-head">
        <h1>{m.spendingReports.title}</h1>
        <Button onClick={() => window.print()}>{m.ledger.print}</Button>
      </div>
      <nav className="tabs" aria-label={m.spendingReports.title}>
        {(Object.keys(m.spendingReports.show) as Show[]).map((one) => (
          <Link
            key={one}
            to="/s/$societyId/spending-reports"
            params={params}
            search={{ show: one }}
            className="tab"
            aria-current={one === show ? "page" : undefined}
          >
            {m.spendingReports.show[one]}
          </Link>
        ))}
      </nav>
      {show === "ageing" ? <Ageing /> : show === "tds" ? <Tds /> : <Gst />}
    </>
  );
}

type Span = { start: string; end: string };

/** From the start of the year until today, unless somebody chooses. */
function useSpan(): [Span, (span: Span) => void] {
  const year = yearOf(useYears().data?.items ?? [], today());
  const [chosen, setChosen] = useState<Span | null>(null);
  return [chosen ?? { start: year?.starts_on ?? today(), end: today() }, setChosen];
}

function Range({ span, change }: { span: Span; change: (span: Span) => void }) {
  return (
    <form
      className="range"
      key={`${span.start}-${span.end}`}
      onSubmit={(event) => {
        event.preventDefault();
        const values = new FormData(event.currentTarget);
        change({ start: required(values, "start"), end: required(values, "end") });
      }}
    >
      <Text name="start" label={m.spendingReports.from} type="date" required defaultValue={span.start} />
      <Text name="end" label={m.spendingReports.to} type="date" required defaultValue={span.end} />
      <Button type="submit">{m.spendingReports.see}</Button>
    </form>
  );
}

function Ageing() {
  const societyId = useSocietyId();
  const [asOf, setAsOf] = useState(today());
  const query = useRead(["expenses", "ageing", asOf], (api, path) =>
    api.GET(`${S}/vendor-ageing`, { params: { path, query: { as_of: asOf } } }),
  );
  const report = query.data;
  const agrees =
    report?.totals.owed === report?.owed_in_books &&
    report?.totals.held_back === report?.held_back_in_books &&
    report?.totals.advance === report?.advance_in_books;
  const figures = (row: Schemas["VendorAgeingRow"]) =>
    [...row.amounts, row.owed, row.held_back, row.advance].map((amount, place) => <Figure key={place} of={amount} blank />);
  return (
    <>
      <form
        className="range"
        onSubmit={(event) => {
          event.preventDefault();
          setAsOf(required(new FormData(event.currentTarget), "as_of"));
        }}
      >
        <Text name="as_of" label={m.spendingReports.asOf} type="date" required defaultValue={asOf} />
        <Button type="submit">{m.spendingReports.see}</Button>
      </form>
      {query.isError && <Failure error={query.error} />}
      {query.isPending && <Loading />}
      {report?.rows.length === 0 && <p className="quiet">{m.spendingReports.nobody}</p>}
      {report && report.rows.length > 0 && (
        <>
          <div className="scroll">
            <table className="figures-table close">
              <thead>
                <tr>
                  <th scope="col">{m.spendingReports.vendor}</th>
                  {[...m.spendingReports.ages, m.spendingReports.owed, m.spendingReports.heldBack, m.spendingReports.advance].map((name) => (
                    <th key={name} scope="col" className="figure">
                      {name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {report.rows.map((row) => (
                  <tr key={row.vendor_id}>
                    <th scope="row">
                      <Link to="/s/$societyId/vendors/$vendorId" params={{ societyId, vendorId: row.vendor_id }}>
                        {row.name}
                      </Link>
                    </th>
                    {figures(row)}
                  </tr>
                ))}
                <tr className="sum last">
                  <th scope="row">{m.spendingReports.all}</th>
                  {figures(report.totals)}
                </tr>
              </tbody>
            </table>
          </div>
          <p className={agrees ? "quiet" : "notice bad"}>{agrees ? m.spendingReports.agrees : m.spendingReports.differs}</p>
        </>
      )}
    </>
  );
}

function Tds() {
  const [span, setSpan] = useSpan();
  const query = useRead(["expenses", "tds", span], (api, path) => api.GET(`${S}/tds-register`, { params: { path, query: span } }));
  return (
    <>
      <ToPay />
      <h2>{m.spendingReports.kept}</h2>
      <Range span={span} change={setSpan} />
      {query.isError && <Failure error={query.error} />}
      {query.isPending && <Loading />}
      {query.data?.items.length === 0 && <p className="quiet">{m.spendingReports.nothing}</p>}
      {query.data && query.data.items.length > 0 && (
        <div className="scroll">
          <table className="figures-table close">
            <thead>
              <tr>
                <th scope="col">{m.spendingReports.day}</th>
                <th scope="col">{m.spendingReports.vendor}</th>
                <th scope="col">{m.spendingReports.section}</th>
                <th scope="col" className="figure">
                  {m.spendingReports.base}
                </th>
                <th scope="col" className="figure">
                  {m.spendingReports.rate}
                </th>
                <th scope="col" className="figure">
                  {m.spendingReports.tax}
                </th>
                <th scope="col">{m.spendingReports.deposited}</th>
              </tr>
            </thead>
            <tbody>
              {query.data.items.map((row) => (
                <tr key={row.id}>
                  <td className="nowrap">{formatDay(row.withheld_on)}</td>
                  <th scope="row">
                    {row.vendor}
                    <span className="quiet under">
                      {m.spendingReports.pan} {row.pan ?? m.spendingReports.noPan}, {row.document}
                    </span>
                  </th>
                  <td>{row.section}</td>
                  <Figure of={row.base} />
                  <td className="figure">{row.rate.replace(/\.0+$/, "")}%</td>
                  <Figure of={row.amount} />
                  <td>
                    {row.deposited_on
                      ? formatDay(row.deposited_on)
                      : row.waiting
                        ? m.spendingReports.waiting
                        : `${m.spendingReports.dueBy} ${formatDay(row.due_on)}`}
                    <span className="quiet under">{row.challan}</span>
                  </td>
                </tr>
              ))}
              <tr className="sum last">
                <th scope="row" colSpan={5}>
                  {m.spendingReports.all}
                </th>
                <Figure of={query.data.total} />
                <td />
              </tr>
            </tbody>
          </table>
        </div>
      )}
      <p className="quiet">{m.spendingReports.confirm}</p>
    </>
  );
}

/** Tax that nobody has asked to pay yet. One challan can cover several deductions. */
function ToPay() {
  const societyId = useSocietyId();
  const navigate = useNavigate();
  const mayPrepare = useMay("expenses.payment.prepare");
  const choices = useChoices();
  const [left, setLeft] = useState<string[]>([]);
  const [paying, setPaying] = useState(false);
  const keyFor = useKeyFor();
  const query = useRead(["expenses", "tds", "to-pay"], (api, path) => api.GET(`${S}/tds-to-pay`, { params: { path } }));
  if (!query.data) return null;
  const chosen = query.data.items.filter((row) => !left.includes(row.id)).map((row) => row.id);
  return (
    <section className="panel no-print">
      <h2>{m.spendingReports.toPay}</h2>
      {query.data.items.length === 0 && <p className="quiet">{m.spendingReports.noneToPay}</p>}
      {query.data.items.length > 0 && mayPrepare && <p className="quiet">{m.spendingReports.toPayHelp}</p>}
      <ul className="rows">
        {query.data.items.map((row) => (
          <li key={row.id}>
            {mayPrepare ? (
              <label className="tick">
                <input
                  type="checkbox"
                  checked={!left.includes(row.id)}
                  aria-label={m.spendingReports.choose(row.vendor, formatMoney(row.amount))}
                  onChange={(event) => setLeft(event.target.checked ? left.filter((one) => one !== row.id) : [...left, row.id])}
                />
                {row.vendor}
              </label>
            ) : (
              <span>{row.vendor}</span>
            )}
            <strong>{formatMoney(row.amount)}</strong>
            <span className="quiet">
              {row.document}. {m.spendingReports.dueBy} {formatDay(row.due_on)}
            </span>
          </li>
        ))}
      </ul>
      {mayPrepare && chosen.length > 0 && (
        <div className="actions">
          <Button look="main" onClick={() => setPaying(true)}>
            {m.spendingReports.payTax}
          </Button>
        </div>
      )}
      {paying && choices.data && (
        <FormDialog<Payment>
          title={m.spendingReports.payTax}
          submit={m.vendorPayments.handIn}
          close={() => setPaying(false)}
          send={(values) => (api, path) => {
            const body: Schemas["VendorPaymentInput"] = {
              kind: "tax",
              method: required(values, "method") as Payment["method"],
              money_account_id: required(values, "money_account_id"),
              purpose: required(values, "purpose"),
              withholding_ids: chosen,
            };
            return api.POST(`${S}/vendor-payments`, { params: { path, header: keyFor(body) }, body });
          }}
          done={(saved) => void navigate({ to: "/s/$societyId/vendor-payments/$paymentId", params: { societyId, paymentId: saved.id } })}
        >
          <HowToPay choices={choices.data} />
          <Text name="purpose" label={m.vendorPayments.purpose} required defaultValue={m.spendingReports.paysTax} />
        </FormDialog>
      )}
    </section>
  );
}

function Gst() {
  const societyId = useSocietyId();
  const [span, setSpan] = useSpan();
  const query = useRead(["expenses", "gst", span], (api, path) => api.GET(`${S}/gst-purchases`, { params: { path, query: span } }));
  const report = query.data;
  return (
    <>
      <Range span={span} change={setSpan} />
      {query.isError && <Failure error={query.error} />}
      {query.isPending && <Loading />}
      {report?.items.length === 0 && <p className="quiet">{m.spendingReports.nothing}</p>}
      {report && report.items.length > 0 && (
        <div className="scroll">
          <table className="figures-table close">
            <thead>
              <tr>
                <th scope="col">{m.spendingReports.bill}</th>
                <th scope="col">{m.spendingReports.gstin}</th>
                {[
                  m.spendingReports.rate, m.spendingReports.taxable, m.spendingReports.central, m.spendingReports.state,
                  m.spendingReports.integrated, m.spendingReports.claimed,
                ].map((name) => (
                  <th key={name} scope="col" className="figure">
                    {name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {report.items.map((row) => (
                <tr key={`${row.bill_id}-${row.rate}-${row.claimed}`}>
                  <th scope="row">
                    <Link to="/s/$societyId/vendor-bills/$billId" params={{ societyId, billId: row.bill_id }}>
                      {m.vendorBills.of(row.vendor, row.their_number)}
                    </Link>
                    <span className="quiet under">
                      {[formatDay(row.invoice_date), row.reverse_charge && m.spendingReports.reverse].filter(Boolean).join(", ")}
                    </span>
                  </th>
                  <td>{row.gstin}</td>
                  <td className="figure">{row.rate.replace(/\.0+$/, "")}%</td>
                  {[row.taxable, row.central, row.state, row.integrated, row.claimed].map((amount, place) => (
                    <Figure key={place} of={amount} blank />
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {report && report.items.length > 0 && (
        <dl className="counts">
          {[
            [m.spendingReports.taxable, report.taxable],
            [m.vendorBills.gst, report.tax],
            [m.spendingReports.claimed, report.claimed],
          ].map(([name, amount]) => (
            <div key={name}>
              <dt>{name}</dt>
              <dd>{formatMoney(amount!)}</dd>
            </div>
          ))}
        </dl>
      )}
    </>
  );
}
