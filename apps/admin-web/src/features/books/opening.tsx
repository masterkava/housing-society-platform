import type { Schemas } from "@hsp/api-client";
import { ApiError, fieldErrors, formatDay, formatMoney, isNothing } from "@hsp/domain";
import { Badge, Button, Failure, Loading } from "@hsp/ui-web";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { S, useChange, useMay, useSocietyId } from "../../app/api";
import { entry, FormDialog, Pick, ReasonDialog, required, Text } from "../../app/form";
import { m, words } from "../../i18n";
import { type Broken, BrokenFile, readStatement } from "../cells";
import { type Due, DUES_TEMPLATE, readDues } from "./dues-file";
import { emptyRow, filled, LineEditor, lineOf, type Row, rowOf } from "./line-editor";
import {
  type Account,
  type Deposit,
  Figure,
  type Fund,
  NotStarted,
  typedAmount,
  useAccounts,
  useDeposits,
  useFunds,
  useOpening,
  useYears,
} from "./shared";

type Opening = Schemas["OpeningView"];
type Advance = Schemas["AdvanceInput-Output"];
type State = Schemas["OpeningState"];
type Brought = Schemas["BroughtDueView"];

export function OpeningPage() {
  const societyId = useSocietyId();
  const mayPrepare = useMay("billing.opening.prepare");
  const years = useYears();
  const opening = useOpening();
  const accounts = useAccounts();
  const funds = useFunds();
  const deposits = useDeposits();
  const failed = [years, opening, accounts, funds, deposits].find((query) => query.isError);
  if (years.data?.items.length === 0) return <NotStarted />;
  if (failed?.error) return <Failure error={failed.error} />;
  if (!years.data || !opening.data || !accounts.data || !funds.data || !deposits.data) return <Loading />;
  const found = opening.data.opening;
  // Books may begin in the middle of a year. Its periods then begin later than the year.
  const year = years.data.items.at(-1)!;
  const first = year.periods.map((period) => period.starts_on).sort()[0] ?? year.starts_on;
  const parts = {
    accounts: accounts.data.items,
    funds: funds.data.items,
    deposits: deposits.data.items,
  };
  return (
    <>
      <Link to="/s/$societyId/books" params={{ societyId }} className="back">
        {m.books.title}
      </Link>
      <div className="page-head">
        <h1>{m.opening.title}</h1>
        {found && (
          <Badge tone={found.status === "posted" ? "good" : found.status === "submitted" ? "warn" : "plain"}>
            {m.voucherStatus[found.status]}
          </Badge>
        )}
      </div>
      <p className="lead">{m.opening.lead(formatDay(found?.on ?? first))}</p>
      {found?.status === "draft" && found.decision_reason && (
        <p className="notice warn">{m.voucher.sentBack(found.decided_by, found.decision_reason)}</p>
      )}
      {!found && !mayPrepare && <p>{m.opening.none}</p>}
      {mayPrepare && (!found || found.status === "draft") ? (
        <Editor key={found?.version ?? 0} opening={found} brought={opening.data.brought} first={first} {...parts} />
      ) : (
        found && <Finished opening={found} {...parts} />
      )}
    </>
  );
}

interface Parts {
  accounts: Account[];
  funds: Fund[];
  deposits: Deposit[];
}

function Editor(props: Parts & { opening: Opening | null; brought: Brought[]; first: string }) {
  const { opening, accounts, funds, deposits } = props;
  const general = funds.find((fund) => fund.general)?.id ?? "";
  const [rows, setRows] = useState<Row[]>(() =>
    opening?.lines.length
      ? opening.lines.map((line) => rowOf({ ...line, sub_ledger_name: line.party_name }))
      : [emptyRow(general), emptyRow(general)],
  );
  const [dues, setDues] = useState<Due[]>(opening?.dues ?? []);
  const [advances, setAdvances] = useState<Advance[]>(opening?.advances ?? []);
  const [interestKnown, setInterestKnown] = useState(opening?.interest_known ?? true);
  const [changed, setChanged] = useState(false);
  const [adding, setAdding] = useState<"due" | "advance" | "brought" | null>(null);
  const [unread, setUnread] = useState<string | null>(null);
  const save = useChange<State>(() => (api, path) =>
    api.PUT(`${S}/opening-balance`, {
      params: { path },
      body: {
        version: opening?.version ?? 0,
        interest_known: interestKnown,
        lines: filled(rows).map((row) => {
          const { cost_centre_id: _, ...line } = lineOf(row, accounts);
          return line;
        }),
        dues,
        advances,
      },
    }),
  );
  const handIn = useChange<State>(() => (api, path) =>
    api.POST(`${S}/opening-balance/submit`, { params: { path } }),
  );
  /** Every change makes what the server said about the last draft out of date. */
  const edit =
    <T,>(set: (value: T) => void) =>
    (value: T) => {
      setChanged(true);
      save.reset();
      set(value);
    };
  const problems: Record<string, string> = save.isError ? fieldErrors(save.error) : {};
  if (!changed)
    for (const { field, code } of opening?.problems ?? []) problems[field.replace(/^body\./, "")] ??= code;
  const listed = new Set([...dues, ...advances].map(({ flat }) => flat.toLowerCase()));
  const waiting = props.brought.filter(({ flat }) => !listed.has(flat.toLowerCase()));
  return (
    <>
      {waiting.length > 0 && <BroughtDues brought={waiting} take={() => setAdding("brought")} />}
      {[save, handIn].map((one, place) => one.isError && <Failure key={place} error={one.error} />)}
      <h2>{m.opening.lines}</h2>
      <p className="quiet">{m.opening.linesHelp}</p>
      <LineEditor
        rows={rows}
        change={edit(setRows)}
        accounts={accounts}
        funds={funds}
        deposits={deposits}
        problems={problems}
      />
      <section className="panel spaced">
        <div className="page-head">
          <h2>{m.opening.dues}</h2>
          <Button onClick={() => setAdding("due")}>{m.opening.addDue}</Button>
        </div>
        <p className="quiet">{m.opening.duesHelp}</p>
        <label className="tick">
          <input
            type="checkbox"
            checked={interestKnown}
            onChange={(event) => edit(setInterestKnown)(event.target.checked)}
          />
          {m.opening.interestKnown}
        </label>
        <DueRows dues={dues} problems={problems} remove={(row) => edit(setDues)(dues.filter((one) => one !== row))} />
        <details>
          <summary>{m.opening.fromFile}</summary>
          <p>{m.opening.replaces}</p>
          <label className="file">
            <span>{m.opening.file}</span>
            <input
              type="file"
              accept=".xlsx,.xls,.csv,.txt,text/csv"
              aria-label={m.opening.file}
              onChange={(event) => {
                const chosen = event.target.files?.[0];
                event.target.value = "";
                if (!chosen) return;
                void readStatement(chosen).then((cells) => {
                  const { rows: read, missing } = readDues(cells);
                  const wrong = missing.length ? m.opening.unreadable(missing.join(", ")) : read.length ? null : m.opening.noRows;
                  setUnread(wrong);
                  if (!wrong) edit(setDues)(read);
                }, (error: unknown) => setUnread(m.import.broken[error instanceof BrokenFile ? error.why : ("unreadable" satisfies Broken)]));
              }}
            />
          </label>
          {unread && (
            <p className="notice bad" role="alert">
              {unread}
            </p>
          )}
          <a
            className="button plain"
            download="unpaid-bills.csv"
            href={`data:text/csv;charset=utf-8,${encodeURIComponent(`\uFEFF${DUES_TEMPLATE}`)}`}
          >
            {m.opening.template}
          </a>
        </details>
      </section>
      <section className="panel">
        <div className="page-head">
          <h2>{m.opening.advances}</h2>
          <Button onClick={() => setAdding("advance")}>{m.opening.addAdvance}</Button>
        </div>
        <AdvanceRows
          advances={advances}
          problems={problems}
          remove={(row) => edit(setAdvances)(advances.filter((one) => one !== row))}
        />
      </section>
      {opening && !changed && <Agreement opening={opening} />}
      {changed && <p className="quiet">{m.opening.unsaved}</p>}
      <div className="actions">
        <Button look={changed || !opening ? "main" : "plain"} busy={save.isPending} onClick={() => save.mutate()}>
          {m.opening.save}
        </Button>
        {opening && !changed && opening.problems.length === 0 && (
          <Button look="main" busy={handIn.isPending} onClick={() => handIn.mutate()}>
            {m.opening.handIn}
          </Button>
        )}
      </div>
      {adding === "brought" && (
        <TakeOverDialog
          funds={funds}
          first={props.first}
          close={() => setAdding(null)}
          take={(fund, day) => {
            const owing = waiting.filter((one) => !isNothing(one.principal) || !isNothing(one.interest));
            const ahead = waiting.filter((one) => !isNothing(one.advance));
            if (owing.some((one) => !isNothing(one.interest))) setInterestKnown(true);
            edit(setAdvances)([...advances, ...ahead.map(({ flat, advance }) => ({ flat, fund, reference: null, amount: advance }))]);
            edit(setDues)([
              ...dues,
              ...owing.map(({ flat, since, principal, interest }) => ({
                flat, due_on: since ?? day, reference: null, fund, principal, interest, tax: "0",
              })),
            ]); // prettier-ignore
          }}
        />
      )}
      {adding && adding !== "brought" && (
        <AddDialog
          what={adding}
          funds={funds}
          interestKnown={interestKnown}
          close={() => setAdding(null)}
          addDue={(due) => edit(setDues)([...dues, due])}
          addAdvance={(advance) => edit(setAdvances)([...advances, advance])}
        />
      )}
    </>
  );
}

/** What came with the society's list of flats. Nothing of it is in the books before the accountant
 * takes it over and the treasurer has approved. */
function BroughtDues({ brought, take }: { brought: Brought[]; take: () => void }) {
  return (
    <section className="panel next">
      <h2>{m.opening.brought(brought.length)}</h2>
      <p>{m.opening.broughtHelp}</p>
      <details>
        <summary>{m.opening.broughtShow}</summary>
        <div className="preview-table" tabIndex={0} role="region" aria-label={m.opening.broughtShow}>
          <table className="figures-table close">
            <thead>
              <tr>
                <th scope="col">{m.opening.flat}</th>
                <th scope="col">{m.opening.since}</th>
                {(["principal", "interest"] as const).map((name) => (
                  <th scope="col" className="figure" key={name}>
                    {m.opening[name]}
                  </th>
                ))}
                <th scope="col" className="figure">
                  {m.opening.kind.advances}
                </th>
              </tr>
            </thead>
            <tbody>
              {brought.map((one) => (
                <tr key={one.flat}>
                  <th scope="row">{one.flat}</th>
                  <td>{one.since && formatDay(one.since)}</td>
                  <Typed of={one.principal} />
                  <Typed of={one.interest} />
                  <Typed of={one.advance} />
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
      <Button look="main" onClick={take}>
        {m.opening.takeOver}
      </Button>
    </section>
  );
}

function TakeOverDialog(props: { funds: Fund[]; first: string; close: () => void; take: (fund: string, day: string) => void }) {
  const active = props.funds.filter((fund) => fund.active);
  return (
    <FormDialog<null>
      title={m.opening.takeOver}
      submit={m.opening.takeOver}
      close={props.close}
      send={(values) => async () => {
        props.take(required(values, "fund"), required(values, "due_on"));
        return { data: null, response: new Response(null, { status: 200 }) };
      }}
    >
      <Pick
        name="fund"
        label={m.ledger.fund}
        help={m.opening.takeOverFund}
        options={Object.fromEntries(active.map((fund) => [fund.name, fund.name]))}
        defaultValue={active.find((fund) => fund.general)?.name}
      />
      <Text name="due_on" label={m.opening.takeOverDay} help={m.opening.takeOverDayHelp} type="date" required defaultValue={props.first} />
    </FormDialog>
  );
}

/** Adds a row to the draft on this page. Nothing is sent before the draft is saved. */
function AddDialog(props: {
  what: "due" | "advance";
  funds: Fund[];
  interestKnown: boolean;
  close: () => void;
  addDue: (due: Due) => void;
  addAdvance: (advance: Advance) => void;
}) {
  const names = Object.fromEntries(props.funds.filter((fund) => fund.active).map((fund) => [fund.name, fund.name]));
  const due = props.what === "due";
  return (
    <FormDialog<null>
      title={due ? m.opening.addDue : m.opening.addAdvance}
      submit={m.common.add}
      close={props.close}
      send={(values) => async () => {
        const row = {
          flat: required(values, "flat"),
          reference: entry(values, "reference"),
          fund: required(values, "fund"),
        };
        const amount = (name: string) => typedAmount(required(values, name));
        const wrong = ["principal", "interest", "tax", "amount"].filter(
          (name) => values.get(name) && !/^\d+(\.\d{1,2})?$/.test(amount(name)),
        );
        if (wrong.length)
          throw new ApiError({
            code: "request.invalid",
            errors: wrong.map((field) => ({ field, code: "decimal_parsing", message: "" })),
          });
        if (due)
          props.addDue({
            ...row,
            due_on: required(values, "due_on"),
            principal: amount("principal"),
            interest: props.interestKnown ? amount("interest") : "0",
            tax: amount("tax"),
          });
        else props.addAdvance({ ...row, amount: amount("amount") });
        return { data: null, response: new Response(null, { status: 200 }) };
      }}
    >
      <div className="pair">
        <Text name="flat" label={m.opening.flat} required maxLength={40} autoFocus />
        {due && <Text name="due_on" label={m.opening.due} type="date" required />}
        <Text name="reference" label={m.opening.bill} help={m.common.optional} />
      </div>
      <Pick name="fund" label={m.ledger.fund} options={names} />
      <div className="pair">
        {(due ? (["principal", ...(props.interestKnown ? ["interest" as const] : []), "tax"] as const) : (["amount"] as const)).map(
          (name) => (
            <Text key={name} name={name} label={m.opening[name]} inputMode="decimal" required={name === "principal" || name === "amount"} />
          ),
        )}
      </div>
    </FormDialog>
  );
}

const wrongIn = (problems: Record<string, string>, part: string, place: number) =>
  Object.entries(problems).find(([name]) => name.startsWith(`${part}.${place}.`))?.[1];

function RowEnd(props: { flat: string; place: number; remove: (() => void) | undefined }) {
  if (!props.remove) return null;
  return (
    <td>
      <button
        type="button"
        className="as-link"
        aria-label={m.opening.removeRow(props.flat, props.place + 1)}
        onClick={props.remove}
      >
        {m.common.remove}
      </button>
    </td>
  );
}

const Wrong = ({ code }: { code: string | undefined }) =>
  code ? <p className="field-error">{words.fields[code] ?? words.fields.other}</p> : null;

/** A file may hold thousands. The page shows the ones with a problem and the first of the others. */
const SHOWN = 100;

function DueRows(props: { dues: Due[]; problems?: Record<string, string>; remove?: (due: Due) => void }) {
  const { dues, problems = {}, remove } = props;
  if (dues.length === 0) return null;
  const all = dues.map((due, place) => ({ due, place, wrong: wrongIn(problems, "dues", place) }));
  const shown = all.length > SHOWN ? [...all.filter((row) => row.wrong), ...all.filter((row) => !row.wrong)].slice(0, SHOWN) : all;
  return (
    <div className="scroll">
      <table className="figures-table">
        <thead>
          <tr>
            <th scope="col">{m.opening.flat}</th>
            <th scope="col">{m.opening.due}</th>
            <th scope="col">{m.opening.bill}</th>
            <th scope="col">{m.ledger.fund}</th>
            {(["principal", "interest", "tax"] as const).map((name) => (
              <th scope="col" className="figure" key={name}>
                {m.opening[name]}
              </th>
            ))}
            {remove && <td />}
          </tr>
        </thead>
        <tbody>
          {shown.map(({ due, place, wrong }) => (
            <tr key={place}>
              <th scope="row">
                {due.flat}
                <Wrong code={wrong} />
              </th>
              <td className="nowrap">{/^\d{4}-\d{2}-\d{2}$/.test(due.due_on) ? formatDay(due.due_on) : due.due_on}</td>
              <td>{due.reference}</td>
              <td>{due.fund}</td>
              <Typed of={due.principal} />
              <Typed of={due.interest} />
              <Typed of={due.tax} />
              <RowEnd flat={due.flat} place={place} remove={remove && (() => remove(due))} />
            </tr>
          ))}
        </tbody>
      </table>
      {all.length > shown.length && <p className="quiet">{m.opening.andMore(all.length - shown.length)}</p>}
    </div>
  );
}

/** What came from a file may not be an amount at all. Then it stands there as it was typed. */
function Typed({ of = "0" }: { of?: string | number | undefined }) {
  const text = String(of);
  const amount = /^\d+(\.\d{1,2})?$/.exec(text);
  if (!amount) return <td className="figure">{text}</td>;
  return <Figure of={amount[1] ? text.padEnd(text.indexOf(".") + 3, "0") : text} blank />;
}

function AdvanceRows(props: {
  advances: Advance[];
  problems?: Record<string, string>;
  remove?: (advance: Advance) => void;
}) {
  const { advances, problems = {}, remove } = props;
  if (advances.length === 0) return null;
  return (
    <div className="scroll">
      <table className="figures-table">
        <thead>
          <tr>
            <th scope="col">{m.opening.flat}</th>
            <th scope="col">{m.opening.bill}</th>
            <th scope="col">{m.ledger.fund}</th>
            <th scope="col" className="figure">
              {m.opening.amount}
            </th>
            {remove && <td />}
          </tr>
        </thead>
        <tbody>
          {advances.map((advance, place) => (
            <tr key={place}>
              <th scope="row">
                {advance.flat}
                <Wrong code={wrongIn(problems, "advances", place)} />
              </th>
              <td>{advance.reference}</td>
              <td>{advance.fund}</td>
              <Typed of={advance.amount} />
              <RowEnd flat={advance.flat} place={place} remove={remove && (() => remove(advance))} />
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Whether both sides of the trial balance are equal, and the flats add up to it. */
function Agreement({ opening }: { opening: Opening }) {
  const whole = opening.problems.filter(({ field }) => !/\.\d+\./.test(field));
  return (
    <section className="panel">
      <h2>{m.opening.agree}</h2>
      <dl className="counts">
        <div>
          <dt>{m.ledger.debit}</dt>
          <dd>{formatMoney(opening.debit)}</dd>
        </div>
        <div>
          <dt>{m.ledger.credit}</dt>
          <dd>{formatMoney(opening.credit)}</dd>
        </div>
        <div className={isNothing(opening.difference) ? "" : "off"}>
          <dt>{m.ledger.difference}</dt>
          <dd>{formatMoney(opening.difference)}</dd>
        </div>
      </dl>
      {opening.agreements.length > 0 && (
        <div className="scroll">
          <table className="figures-table">
            <thead>
              <tr>
                <th scope="col">{m.ledger.fund}</th>
                <th scope="col" className="figure">
                  {m.opening.inBooks}
                </th>
                <th scope="col" className="figure">
                  {m.opening.byFlat}
                </th>
                <th scope="col" className="figure">
                  {m.ledger.difference}
                </th>
              </tr>
            </thead>
            <tbody>
              {opening.agreements.map((one) => (
                <tr key={`${one.kind}-${one.fund_id}`} className={isNothing(one.difference) ? "" : "off"}>
                  <th scope="row">
                    {m.opening.kind[one.kind]}, {one.fund_name}
                  </th>
                  <Figure of={one.in_books} />
                  <Figure of={one.by_flat} />
                  <Figure of={one.difference} />
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {opening.problems.length > 0 && (
        <div className="notice warn">
          <p>{m.opening.problems}</p>
          <ul>
            {[...new Set((whole.length ? whole : opening.problems).map(({ code }) => code))].map((code) => (
              <li key={code}>{words.fields[code] ?? words.fields.other}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

/** Handed in or posted: to read, and for the treasurer to decide. */
function Finished({ opening, accounts, funds, deposits }: Parts & { opening: Opening }) {
  const societyId = useSocietyId();
  const mayApprove = useMay("billing.opening.approve");
  const mayPrepare = useMay("billing.opening.prepare");
  const [step, setStep] = useState<"post" | "reject" | null>(null);
  const takeBack = useChange<State>(() => (api, path) =>
    api.POST(`${S}/opening-balance/withdraw`, { params: { path } }),
  );
  const account = new Map(accounts.map((one) => [one.id, one]));
  const fund = new Map(funds.map((one) => [one.id, one.name]));
  const deposit = new Map(deposits.map((one) => [one.id, one.reference]));
  return (
    <>
      <p className="quiet">
        {opening.prepared_by_me ? m.voucher.preparedByMe : m.voucher.prepared(opening.prepared_by)}
      </p>
      {opening.entry_id && (
        <p>
          <Link to="/s/$societyId/entries/$entryId" params={{ societyId, entryId: opening.entry_id }}>
            {m.opening.entry}
          </Link>
        </p>
      )}
      {takeBack.isError && <Failure error={takeBack.error} />}
      <Agreement opening={opening} />
      {opening.status === "submitted" && (
        <div className="actions above">
          {mayApprove && !opening.prepared_by_me && (
            <>
              <Button look="main" onClick={() => setStep("post")}>
                {m.opening.post}
              </Button>
              <Button onClick={() => setStep("reject")}>{m.voucher.reject}</Button>
            </>
          )}
          {mayPrepare && (
            <Button busy={takeBack.isPending} onClick={() => takeBack.mutate()}>
              {m.voucher.takeBack}
            </Button>
          )}
        </div>
      )}
      <h2>{m.opening.lines}</h2>
      <div className="scroll">
        <table className="figures-table">
          <thead>
            <tr>
              <th scope="col">{m.ledger.account}</th>
              <th scope="col">{m.ledger.fund}</th>
              <th scope="col" className="figure">
                {m.ledger.debit}
              </th>
              <th scope="col" className="figure">
                {m.ledger.credit}
              </th>
            </tr>
          </thead>
          <tbody>
            {opening.lines.map((line, place) => {
              const about = line.sub_ledger_id ?? "";
              return (
                <tr key={place}>
                  <th scope="row">
                    {account.get(line.account_id)?.code} {account.get(line.account_id)?.name}{" "}
                    <span className="quiet">{line.party_name ?? deposit.get(about)}</span>
                  </th>
                  <td>{fund.get(line.fund_id)}</td>
                  <Typed of={line.debit} />
                  <Typed of={line.credit} />
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {opening.dues.length > 0 && <h2>{m.opening.dues}</h2>}
      <DueRows dues={opening.dues} />
      {opening.advances.length > 0 && <h2>{m.opening.advances}</h2>}
      <AdvanceRows advances={opening.advances} />
      {step === "post" && (
        <FormDialog
          title={m.opening.post}
          submit={m.opening.post}
          close={() => setStep(null)}
          send={() => (api, path) => api.POST(`${S}/opening-balance/post`, { params: { path } })}
        >
          <p>{m.opening.postHelp}</p>
        </FormDialog>
      )}
      {step === "reject" && (
        <ReasonDialog
          title={m.voucher.reject}
          submit={m.voucher.reject}
          help={m.voucher.rejectHelp}
          close={() => setStep(null)}
          send={(reason) => (api, path) =>
            api.POST(`${S}/opening-balance/reject`, { params: { path }, body: { reason } })
          }
        />
      )}
    </>
  );
}
