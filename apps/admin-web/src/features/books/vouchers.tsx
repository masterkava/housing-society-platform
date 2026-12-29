import type { Schemas } from "@hsp/api-client";
import { ApiError, fieldErrors, formatDay, formatInstant, formatMoney, isNothing, today } from "@hsp/domain";
import { Badge, Button, Failure, Field, Loading } from "@hsp/ui-web";
import { Link, useNavigate } from "@tanstack/react-router";
import { useDeferredValue, useMemo, useState } from "react";

import { S, useChange, useMay, usePages, useRead, useSocietyId } from "../../app/api";
import { FormDialog, ReasonDialog, required, Text } from "../../app/form";
import { m, words } from "../../i18n";
import { emptyRow, filled, LineEditor, lineOf, type Row, rowOf, useSettled } from "./line-editor";
import { Facts, Figure, LinesTable, NotStarted, useAccounts, useDeposits, useFunds, useYears } from "./shared";

type Voucher = Schemas["VoucherView"];
type VoucherInput = Schemas["VoucherInput"];

export const VOUCHER_TONES = { draft: "plain", submitted: "warn", posted: "good", withdrawn: "plain" } as const;

export function VouchersPage() {
  const params = { societyId: useSocietyId() };
  const years = useYears();
  const mayPrepare = useMay("accounting.journal.create");
  if (years.isPending) return <Loading />;
  if (years.data?.items.length === 0)
    return (
      <>
        <h1>{m.voucher.title}</h1>
        <NotStarted />
      </>
    );
  return (
    <>
      <div className="page-head">
        <h1>{m.voucher.title}</h1>
        {mayPrepare && (
          <Link className="button main" to="/s/$societyId/vouchers/new" params={params}>
            {m.voucher.add}
          </Link>
        )}
      </div>
      <Waiting status="submitted" />
      {mayPrepare && <Waiting status="draft" />}
      <Journal />
    </>
  );
}

function Waiting({ status }: { status: "submitted" | "draft" }) {
  const societyId = useSocietyId();
  const query = usePages(["books", "vouchers", status], (cursor) => (api, path) =>
    api.GET(`${S}/vouchers`, { params: { path, query: { status, limit: 20, ...(cursor ? { cursor } : {}) } } }),
  );
  if (query.isError) return <Failure error={query.error} />;
  if (!query.rows) return <Loading />;
  if (query.rows.length === 0 && status === "draft") return null;
  return (
    <section className={`panel ${status === "submitted" && query.rows.length ? "next" : ""}`}>
      <h2>{status === "submitted" ? m.voucher.waiting : m.voucher.drafts}</h2>
      {query.rows.length === 0 && <p className="quiet">{m.voucher.noWaiting}</p>}
      <ul className="rows">
        {query.rows.map((voucher) => (
          <li key={voucher.id}>
            <Link to="/s/$societyId/vouchers/$voucherId" params={{ societyId, voucherId: voucher.id }}>
              {voucher.narration}
            </Link>
            <strong>{formatMoney(voucher.total)}</strong>
            <span className="quiet">
              {formatDay(voucher.entry_date)}.{" "}
              {voucher.prepared_by_me ? m.voucher.preparedByMe : m.voucher.prepared(voucher.prepared_by)}
            </span>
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

function Journal() {
  const societyId = useSocietyId();
  const [text, setText] = useState("");
  const q = useDeferredValue(text.trim());
  const query = usePages(["books", "journal", q], (cursor) => (api, path) =>
    api.GET(`${S}/journal-entries`, {
      params: { path, query: { limit: 30, ...(q ? { q } : {}), ...(cursor ? { cursor } : {}) } },
    }),
  );
  return (
    <>
      <h2>{m.voucher.journal}</h2>
      <input
        type="search"
        className="search"
        aria-label={m.voucher.search}
        placeholder={m.voucher.search}
        value={text}
        maxLength={60}
        onChange={(event) => setText(event.target.value)}
      />
      {query.isError && <Failure error={query.error} />}
      {query.isPending && <Loading />}
      {query.rows?.length === 0 && <p className="quiet">{m.voucher.noEntries}</p>}
      {query.rows && query.rows.length > 0 && (
        <div className="scroll">
          <table className="figures-table">
            <thead>
              <tr>
                <th scope="col">{m.ledger.date}</th>
                <th scope="col">{m.ledger.number}</th>
                <th scope="col">{m.ledger.narration}</th>
                <th scope="col" className="figure">
                  {m.funds.principal}
                </th>
              </tr>
            </thead>
            <tbody>
              {query.rows.map((entry) => (
                <tr key={entry.id}>
                  <td className="nowrap">{formatDay(entry.entry_date)}</td>
                  <th scope="row" className="nowrap">
                    <Link to="/s/$societyId/entries/$entryId" params={{ societyId, entryId: entry.id }}>
                      {entry.number}
                    </Link>
                  </th>
                  <td>
                    {entry.narration} {entry.reversed && <Badge tone="plain">{m.journal.reversed}</Badge>}
                  </td>
                  <Figure of={entry.total} />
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
    </>
  );
}

function useVoucher(voucher_id: string, enabled = true) {
  return useRead(
    ["books", "voucher", voucher_id],
    (api, path) => api.GET(`${S}/vouchers/{voucher_id}`, { params: { path: { ...path, voucher_id } } }),
    enabled,
  );
}

export function VoucherPage({ voucherId }: { voucherId: string }) {
  const societyId = useSocietyId();
  const navigate = useNavigate();
  const mayPrepare = useMay("accounting.journal.create");
  const mayPost = useMay("accounting.journal.post");
  const [step, setStep] = useState<"post" | "reject" | null>(null);
  const query = useVoucher(voucherId);
  const move = useChange<unknown, "submit" | "withdraw">((what) => (api, path) =>
    api.POST(`${S}/vouchers/{voucher_id}/${what}`, { params: { path: { ...path, voucher_id: voucherId } } }),
  );
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const voucher = query.data;
  const params = { path: { society_id: societyId, voucher_id: voucherId } };
  const reversal = voucher.entry_type === "reversal";
  return (
    <>
      <Link to="/s/$societyId/vouchers" params={{ societyId }} className="back">
        {m.voucher.title}
      </Link>
      <div className="page-head">
        <h1>{voucher.narration}</h1>
        <Badge tone={VOUCHER_TONES[voucher.status]}>{m.voucherStatus[voucher.status]}</Badge>
      </div>
      {voucher.status === "draft" && voucher.decision_reason && (
        <p className="notice warn">{m.voucher.sentBack(voucher.decided_by, voucher.decision_reason)}</p>
      )}
      <section className="panel">
        <Facts
          items={[
            [m.ledger.date, formatDay(voucher.entry_date)],
            [m.voucher.kind, m.entryType[voucher.entry_type]],
            [m.voucher.reference, voucher.reference],
            [m.voucher.late, voucher.reason],
            [m.ledger.total, formatMoney(voucher.total)],
          ]}
        />
        <p className="quiet spaced">
          {voucher.prepared_by_me ? m.voucher.preparedByMe : m.voucher.prepared(voucher.prepared_by)}
        </p>
      </section>
      <LinesTable
        lines={voucher.status === "draft" || voucher.status === "submitted" ? voucher.examined.lines : voucher.lines}
        added={voucher.status === "draft" || voucher.status === "submitted" ? voucher.examined.added_lines : 0}
      />
      {voucher.status !== "posted" && voucher.status !== "withdrawn" && <Problems problems={voucher.examined.problems} />}
      {move.isError && <Failure error={move.error} />}
      {voucher.entry_id && (
        <Link to="/s/$societyId/entries/$entryId" params={{ societyId, entryId: voucher.entry_id }}>
          {m.voucher.seeEntry(voucher.entry_number ?? "")}
        </Link>
      )}
      <div className="actions">
        {voucher.status === "submitted" && mayPost && !voucher.prepared_by_me && (
          <>
            <Button look="main" onClick={() => setStep("post")}>
              {m.voucher.post}
            </Button>
            <Button onClick={() => setStep("reject")}>{m.voucher.reject}</Button>
          </>
        )}
        {voucher.status === "draft" && mayPrepare && (
          <>
            <Button look="main" busy={move.isPending} onClick={() => move.mutate("submit")}>
              {m.voucher.handIn}
            </Button>
            {!reversal && (
              <Link
                className="button plain"
                to="/s/$societyId/vouchers/$voucherId/edit"
                params={{ societyId, voucherId: voucher.id }}
              >
                {m.common.change}
              </Link>
            )}
            <Button busy={move.isPending} onClick={() => move.mutate("withdraw")}>
              {m.voucher.drop}
            </Button>
          </>
        )}
        {voucher.status === "submitted" && mayPrepare && (
          <Button busy={move.isPending} onClick={() => move.mutate("withdraw")}>
            {m.voucher.takeBack}
          </Button>
        )}
      </div>
      {voucher.status === "submitted" && mayPost && voucher.prepared_by_me && (
        <p className="quiet">{m.voucher.needsOther}</p>
      )}
      {step === "post" && (
        <FormDialog<Voucher>
          title={m.voucher.post}
          submit={m.voucher.post}
          close={() => setStep(null)}
          send={() => (api) => api.POST(`${S}/vouchers/{voucher_id}/post`, { params })}
          done={(saved) =>
            saved.entry_id &&
            void navigate({ to: "/s/$societyId/entries/$entryId", params: { societyId, entryId: saved.entry_id } })
          }
        >
          <p>
            <strong>{voucher.narration}</strong>, {formatMoney(voucher.total)}
          </p>
          <p>{m.voucher.postHelp}</p>
        </FormDialog>
      )}
      {step === "reject" && (
        <ReasonDialog
          title={m.voucher.reject}
          submit={m.voucher.reject}
          help={m.voucher.rejectHelp}
          close={() => setStep(null)}
          send={(reason) => (api) => api.POST(`${S}/vouchers/{voucher_id}/reject`, { params, body: { reason } })}
        />
      )}
    </>
  );
}

/** What stands in the way of posting, whichever line it is in. */
function Problems({ problems }: { problems: Schemas["ProblemView"][] }) {
  if (problems.length === 0) return null;
  const line = (field: string) => /^body\.lines\.(\d+)\./.exec(field)?.[1];
  return (
    <ul className="notice warn">
      {problems.map(({ field, code }) => (
        <li key={`${field}-${code}`}>
          {line(field) && `${m.ledger.lineNumber(Number(line(field)) + 1)}: `}
          {words.fields[code] ?? words.fields.other}
        </li>
      ))}
    </ul>
  );
}

export function EditVoucherPage({ voucherId }: { voucherId?: string }) {
  const accounts = useAccounts();
  const funds = useFunds();
  const deposits = useDeposits();
  const voucher = useVoucher(voucherId ?? "", Boolean(voucherId));
  const failed = [accounts, funds, deposits, voucher].find((query) => query.isError);
  if (failed?.error) return <Failure error={failed.error} />;
  if (!accounts.data || !funds.data || !deposits.data || (voucherId && !voucher.data)) return <Loading />;
  if (funds.data.items.length === 0) return <NotStarted />;
  return (
    <VoucherForm
      accounts={accounts.data.items}
      funds={funds.data.items}
      deposits={deposits.data.items}
      {...(voucher.data ? { voucher: voucher.data } : {})}
    />
  );
}

const AMOUNT = /^\d+(\.\d{1,2})?$/;

function VoucherForm(props: {
  voucher?: Voucher;
  accounts: Schemas["AccountView"][];
  funds: Schemas["FundView"][];
  deposits: Schemas["DepositView"][];
}) {
  const societyId = useSocietyId();
  const navigate = useNavigate();
  const { voucher, accounts } = props;
  const general = props.funds.find((fund) => fund.general)?.id ?? "";
  const [head, setHead] = useState({
    entry_type: (voucher?.entry_type ?? "ordinary") as VoucherInput["entry_type"] & string,
    entry_date: voucher?.entry_date ?? today(),
    narration: voucher?.narration ?? "",
    reference: voucher?.reference ?? "",
    reason: voucher?.reason ?? "",
  });
  const [rows, setRows] = useState<Row[]>(() =>
    voucher?.lines.length ? voucher.lines.map(rowOf) : [emptyRow(general), emptyRow(general)],
  );
  // Once it is stored, another attempt changes that one and makes no second.
  const [stored, setStored] = useState(voucher && { id: voucher.id, version: voucher.version });
  const body = useMemo<VoucherInput>(
    () => ({
      ...head,
      reference: head.reference.trim() || null,
      reason: head.reason.trim() || null,
      lines: filled(rows).map((row) => lineOf(row, accounts)),
    }),
    [head, rows, accounts],
  );
  const save = useChange<Voucher, boolean>(
    (handIn) => async (api, path) => {
      const saved = stored
        ? await api.PUT(`${S}/vouchers/{voucher_id}`, {
            params: { path: { ...path, voucher_id: stored.id } },
            body: { ...body, version: stored.version },
          })
        : await api.POST(`${S}/vouchers`, { params: { path }, body });
      if (!saved.data) return saved;
      setStored({ id: saved.data.id, version: saved.data.version });
      return handIn
        ? api.POST(`${S}/vouchers/{voucher_id}/submit`, {
            params: { path: { ...path, voucher_id: saved.data.id } },
          })
        : saved;
    },
    (saved) =>
      void navigate({ to: "/s/$societyId/vouchers/$voucherId", params: { societyId, voucherId: saved.id } }),
  );
  const asked = useSettled(body);
  const sensible =
    asked.entry_date.length === 10 &&
    asked.lines.length > 0 &&
    asked.lines.every((line) => line.account_id && AMOUNT.test(String(line.debit)) && AMOUNT.test(String(line.credit)));
  const preview = useRead(
    ["books", "preview", asked],
    (api, path) =>
      api.POST(`${S}/voucher-previews`, {
        params: { path },
        // The text does not matter for the figures, and may still be empty.
        body: { ...asked, narration: "Preview" },
      }),
    sensible,
  );
  const examined = sensible ? preview.data : undefined;
  // While somebody is still typing, only what is wrong with lines that are complete is worth saying.
  const problems: Record<string, string> = save.isError ? fieldErrors(save.error) : {};
  for (const { field, code } of examined?.problems ?? []) {
    const name = field.replace(/^body\./, "");
    if (name !== "lines" && code !== "one_side") problems[name] ??= code;
  }
  const change = (part: Partial<typeof head>) => {
    save.reset();
    setHead({ ...head, ...part });
  };
  const refused = save.error instanceof ApiError && save.error.code === "request.invalid";
  return (
    <>
      <Link to="/s/$societyId/vouchers" params={{ societyId }} className="back">
        {m.voucher.title}
      </Link>
      <h1>{voucher ? m.voucher.edit : m.voucher.add}</h1>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          save.mutate(true);
        }}
      >
        {save.isError && <Failure error={save.error} />}
        {refused && problems.lines && <p className="field-error">{words.fields[problems.lines]}</p>}
        <section className="panel">
          <Field label={m.ledger.narration} error={problems.narration}>
            {(field) => (
              <input
                {...field}
                value={head.narration}
                maxLength={500}
                autoFocus
                onChange={(event) => change({ narration: event.target.value })}
              />
            )}
          </Field>
          <div className="pair">
            <Field label={m.ledger.date} error={problems.entry_date}>
              {(field) => (
                <input
                  {...field}
                  type="date"
                  required
                  value={head.entry_date}
                  onChange={(event) => change({ entry_date: event.target.value })}
                />
              )}
            </Field>
            <Field label={m.voucher.kind} error={problems.entry_type}>
              {(field) => (
                <select
                  {...field}
                  value={head.entry_type}
                  onChange={(event) => change({ entry_type: event.target.value as typeof head.entry_type })}
                >
                  {Object.entries(m.voucher.kinds).map(([value, text]) => (
                    <option key={value} value={value}>
                      {text}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label={m.voucher.reference} help={m.voucher.referenceHelp} error={problems.reference}>
              {(field) => (
                <input
                  {...field}
                  value={head.reference}
                  maxLength={200}
                  onChange={(event) => change({ reference: event.target.value })}
                />
              )}
            </Field>
          </div>
          {(problems.reason || head.reason) && (
            <Field label={m.voucher.late} help={m.voucher.lateHelp} error={problems.reason}>
              {(field) => (
                <input
                  {...field}
                  value={head.reason}
                  maxLength={500}
                  onChange={(event) => change({ reason: event.target.value })}
                />
              )}
            </Field>
          )}
        </section>
        <h2>{m.voucher.lines}</h2>
        <LineEditor
          rows={rows}
          change={(changed) => {
            save.reset();
            setRows(changed);
          }}
          accounts={accounts}
          funds={props.funds}
          deposits={props.deposits}
          problems={problems}
          buildings
        />
        <Totals examined={examined} />
        <div className="actions">
          <Button type="submit" look="main" busy={save.isPending}>
            {m.voucher.handIn}
          </Button>
          <Button busy={save.isPending} onClick={() => save.mutate(false)}>
            {m.voucher.saveDraft}
          </Button>
        </div>
      </form>
    </>
  );
}

function Totals({ examined }: { examined: Schemas["ExaminedView"] | undefined }) {
  if (!examined) return null;
  const balanced = isNothing(examined.difference);
  return (
    <div className="totals" role="status">
      <dl className="counts">
        <div>
          <dt>{m.ledger.debit}</dt>
          <dd>{formatMoney(examined.debit)}</dd>
        </div>
        <div>
          <dt>{m.ledger.credit}</dt>
          <dd>{formatMoney(examined.credit)}</dd>
        </div>
        <div className={balanced ? "" : "off"}>
          <dt>{m.ledger.difference}</dt>
          <dd>{formatMoney(examined.difference)}</dd>
        </div>
      </dl>
      {balanced && <p className="quiet">{m.voucher.balanced}</p>}
      {examined.added_lines > 0 && (
        <>
          <p>{m.voucher.added(examined.added_lines)}</p>
          <ul className="quiet">
            {examined.lines.slice(-examined.added_lines).map((line, place) => (
              <li key={place}>
                {line.fund_name}: {isNothing(line.debit) ? m.ledger.credit : m.ledger.debit}{" "}
                {formatMoney(isNothing(line.debit) ? line.credit : line.debit)}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

export function EntryPage({ entryId }: { entryId: string }) {
  const societyId = useSocietyId();
  const navigate = useNavigate();
  const mayReverse = useMay("accounting.journal.reverse");
  const [reversing, setReversing] = useState(false);
  const query = useRead(["books", "entry", entryId], (api, path) =>
    api.GET(`${S}/journal-entries/{entry_id}`, { params: { path: { ...path, entry_id: entryId } } }),
  );
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const entry = query.data;
  const other = (ref: Schemas["EntryRef"] | null) =>
    ref && (
      <Link to="/s/$societyId/entries/$entryId" params={{ societyId, entryId: ref.id }}>
        {ref.number}
      </Link>
    );
  return (
    <>
      <Link to="/s/$societyId/vouchers" params={{ societyId }} className="back">
        {m.voucher.title}
      </Link>
      <div className="page-head">
        <div>
          <h1>{entry.narration}</h1>
          <p className="quiet">{entry.number}</p>
        </div>
        {entry.reversible && mayReverse && (
          <Button look="danger" onClick={() => setReversing(true)}>
            {m.journal.reverse}
          </Button>
        )}
      </div>
      <section className="panel">
        <Facts
          items={[
            [m.ledger.date, formatDay(entry.entry_date)],
            [m.voucher.kind, m.entryType[entry.entry_type]],
            [m.voucher.reference, entry.reference],
            [m.journal.late, entry.reason],
            [m.journal.reversedBy, other(entry.reversed_by)],
            [m.journal.reverses, other(entry.reverses)],
            [m.ledger.total, formatMoney(entry.total)],
          ]}
        />
        <p className="quiet spaced">
          {entry.prepared_by && `${m.voucher.prepared(entry.prepared_by)}. `}
          {m.journal.posted(entry.posted_by, formatInstant(entry.posted_at))}.
        </p>
      </section>
      <LinesTable lines={entry.lines} />
      {reversing && (
        <FormDialog<Voucher>
          title={m.journal.reverseTitle(entry.number)}
          submit={m.voucher.handIn}
          close={() => setReversing(false)}
          send={(values) => (api, path) =>
            api.POST(`${S}/journal-entries/{entry_id}/reversal`, {
              params: { path: { ...path, entry_id: entryId } },
              body: { entry_date: required(values, "entry_date"), reason: required(values, "reason") },
            })
          }
          done={(saved) =>
            void navigate({ to: "/s/$societyId/vouchers/$voucherId", params: { societyId, voucherId: saved.id } })
          }
        >
          <p>{m.journal.reverseHelp}</p>
          <Text name="entry_date" label={m.ledger.date} type="date" required defaultValue={today()} />
          <Text name="reason" label={m.common.reason} required minLength={3} maxLength={500} />
        </FormDialog>
      )}
    </>
  );
}
