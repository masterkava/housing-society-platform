import type { Schemas } from "@hsp/api-client";
import { formatDay, formatMoney, howCharged, isNothing, monthsOf, spanName } from "@hsp/domain";
import { type Given, pdfName, readPdf, savePdf } from "@hsp/society-client";
import { Badge, Button, Failure, Loading } from "@hsp/ui-web";
import { useMutation } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

import { S, useApi, useMay, useRead, useSocietyId } from "../../app/api";
import { m } from "../../i18n";
import { Facts, Figure } from "../books/shared";

export const BILL_TONES = { unpaid: "warn", part_paid: "blue", paid: "good", cancelled: "bad" } as const;

/** What the society prints: its name and address above, and nothing of the program around it. */
export function Paper({ title, number, children }: { title: string; number: string; children: ReactNode }) {
  const profile = useRead(
    ["profile"],
    (api, path) => api.GET(`${S}/profile`, { params: { path } }),
    useMay("society.profile.read"),
  ).data;
  const details = profile?.details;
  return (
    <article className="statement paper">
      <header>
        <p className="society-name">{details?.legal_name ?? profile?.name}</p>
        {details && (
          <p className="quiet">
            {[details.address, details.pin_code, details.registration_number].filter(Boolean).join(", ")}
          </p>
        )}
        <h1>{title}</h1>
        <p>{number}</p>
      </header>
      {children}
    </article>
  );
}

/** Above a bill or a receipt: what became of it, and the ways to put it on paper. */
export function PaperActions({ given, children }: { given: Given; children: ReactNode }) {
  const api = useApi();
  const society_id = useSocietyId();
  const get = useMutation({
    mutationFn: async () => savePdf(pdfName(m[given.kind].title, given.number), await readPdf(api, { society_id }, given, false)),
  });
  return (
    <>
      <div className="page-head no-print">
        {children}
        <div className="actions">
          <Button onClick={() => window.print()}>{m.ledger.print}</Button>
          <Button look="main" busy={get.isPending} onClick={() => get.mutate()}>
            {m.bill.download}
          </Button>
        </div>
      </div>
      {get.isError && <Failure error={get.error} />}
    </>
  );
}

export function InvoicePage({ invoiceId }: { invoiceId: string }) {
  const societyId = useSocietyId();
  const query = useRead(["billing", "invoice", invoiceId], (api, path) =>
    api.GET(`${S}/invoices/{invoice_id}`, { params: { path: { ...path, invoice_id: invoiceId } } }),
  );
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const bill = query.data;
  return (
    <>
      <Link to="/s/$societyId/dues/$accountId" params={{ societyId, accountId: bill.account_id }} className="back">
        {m.bill.seeFlat}
      </Link>
      <PaperActions given={{ kind: "bill", id: bill.id, number: bill.number }}>
        <Badge tone={BILL_TONES[bill.state]}>{m.billState[bill.state]}</Badge>
      </PaperActions>
      <Paper title={m.bill.titles[bill.kind]} number={bill.number}>
        <Facts
          items={[
            [m.bill.to, `${bill.billed_to}, ${bill.flat}`],
            [m.bill.period, spanName(bill.starts_on, monthsOf(bill.starts_on, bill.ends_on))],
            [m.bill.date, formatDay(bill.bill_date)],
            [m.bill.dueOn, formatDay(bill.due_on)],
          ]}
        />
        {bill.replaces_id && <p className="quiet">{m.bill.replaces}</p>}
        <div className="scroll">
          <table className="figures-table">
            <thead>
              <tr>
                <th scope="col">{m.bill.what}</th>
                <th scope="col">{m.bill.howMuch}</th>
                <th scope="col" className="figure">
                  {m.bill.amount}
                </th>
              </tr>
            </thead>
            <tbody>
              {bill.lines.map((line, place) => (
                <tr key={place}>
                  <th scope="row">{line.name}</th>
                  <td className="quiet">{line.kind === "charge" && howCharged(line.inputs)}</td>
                  <Figure of={line.amount} />
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr className="sum">
                <th scope="row" colSpan={2}>
                  {m.bill.total}
                </th>
                <Figure of={bill.total} />
              </tr>
              {!isNothing(bill.brought_forward) && (
                <tr>
                  <th scope="row" colSpan={2}>
                    {bill.brought_forward.startsWith("-") ? m.bill.beforeAdvance : m.bill.before}
                  </th>
                  <Figure of={bill.brought_forward} />
                </tr>
              )}
              <tr className="sum last">
                <th scope="row" colSpan={2}>
                  {m.bill.payable}
                </th>
                <Figure of={bill.payable} />
              </tr>
            </tfoot>
          </table>
        </div>
        {bill.payment_note && <p className="spaced">{bill.payment_note}</p>}
        {bill.interest.length > 0 && <Interest rows={bill.interest} />}
      </Paper>
      {bill.state === "part_paid" && <p className="spaced">{m.bill.unpaid(formatMoney(bill.unpaid))}</p>}
    </>
  );
}

function Interest({ rows }: { rows: Schemas["InterestView"][] }) {
  return (
    <div className="scroll spaced">
      <table className="figures-table">
        <caption>{m.bill.interestTitle}</caption>
        <thead>
          <tr>
            <th scope="col">{m.bill.late}</th>
            <th scope="col">{m.bill.period}</th>
            <th scope="col" className="figure">
              {m.bill.days}
            </th>
            <th scope="col" className="figure">
              {m.bill.on}
            </th>
            <th scope="col" className="figure">
              {m.bill.percent}
            </th>
            <th scope="col" className="figure">
              {m.bill.amount}
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, place) => (
            <tr key={place}>
              <th scope="row" className="nowrap">{row.reference ?? m.bill.oldBill}</th>
              <td className="nowrap">{m.reports.between(formatDay(row.since), formatDay(row.until))}</td>
              <td className="figure">{row.days}</td>
              <Figure of={row.principal} />
              <td className="figure">{plainPercent(row.percent)}</td>
              <Figure of={row.amount} />
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** "21.000000" is "21". */
export const plainPercent = (value: string) => (value.includes(".") ? value.replace(/\.?0+$/, "") : value);

export function NotePage({ noteId }: { noteId: string }) {
  const societyId = useSocietyId();
  const query = useRead(["billing", "note", noteId], (api, path) =>
    api.GET(`${S}/billing-notes/{note_id}`, { params: { path: { ...path, note_id: noteId } } }),
  );
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const note = query.data;
  return (
    <>
      <Link to="/s/$societyId/dues/$accountId" params={{ societyId, accountId: note.account_id }} className="back">
        {m.bill.seeFlat}
      </Link>
      <div className="page-head no-print">
        <span />
        <Button onClick={() => window.print()}>{m.ledger.print}</Button>
      </div>
      <Paper title={m.noteKind[note.kind]} number={note.number}>
        <Facts
          items={[
            [m.bill.date, formatDay(note.note_date)],
            [m.corrections.cause, m.noteCause[note.cause]],
            [m.bill.note, note.reason],
          ]}
        />
        <table className="figures-table">
          <tbody>
            {note.lines.map((line, place) => (
              <tr key={place}>
                <th scope="row">{line.name}</th>
                <Figure of={line.amount} />
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="sum last">
              <th scope="row">{m.ledger.total}</th>
              <Figure of={note.total} />
            </tr>
          </tfoot>
        </table>
      </Paper>
    </>
  );
}
