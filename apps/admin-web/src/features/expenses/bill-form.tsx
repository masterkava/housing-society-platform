import type { Schemas } from "@hsp/api-client";
import { ApiError, fieldErrors, isNothing, today } from "@hsp/domain";
import { Button, Failure, Field, Loading } from "@hsp/ui-web";
import { useMutation } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { type ComponentProps, type ReactNode, useId, useState } from "react";

import { S, TAKEN_FILES, uploadFile, useApi, useChange, useRead, useSocietyId } from "../../app/api";
import { m, words } from "../../i18n";
import { useSettled } from "../books/line-editor";
import { typedAmount } from "../books/shared";
import { useBill } from "./bills";
import { BillFigures, BillWarnings } from "./figures";
import { AMOUNT, type Bill, type Choices, named, ruleOptions, useChoices, useKeyFor, useVendors, type Vendor, whyTwo } from "./shared";

type Input = Schemas["BillInput"];

interface Row {
  key: string;
  account: string;
  fund: string;
  amount: string;
  rate: string;
  claim: boolean;
  description: string;
  building: string;
}

const emptyRow = (fund: string): Row => ({
  key: crypto.randomUUID(), account: "", fund, amount: "", rate: "", claim: false, description: "", building: "",
}); // prettier-ignore

const blank = (amount: string) => (isNothing(amount) ? "" : amount);

/** `against` is the bill that a new credit note corrects. */
export function EditBillPage({ billId, against }: { billId?: string; against?: string | undefined }) {
  const choices = useChoices();
  const vendors = useVendors();
  const from = useBill(billId ?? against ?? "", Boolean(billId ?? against));
  const failed = choices.error ?? vendors.error ?? from.error;
  if (failed) return <Failure error={failed} />;
  if (!choices.data || !vendors.data || ((billId || against) && !from.data)) return <Loading />;
  return (
    <BillForm
      choices={choices.data}
      vendors={vendors.data.items}
      from={from.data}
      again={Boolean(billId)}
    />
  );
}

function BillForm(props: { choices: Choices; vendors: Vendor[]; from: Bill | undefined; again: boolean }) {
  const societyId = useSocietyId();
  const navigate = useNavigate();
  const { choices, from } = props;
  const bill = props.again ? from : undefined;
  const against = bill ? bill.against_id : (from?.id ?? null);
  const note = against !== null;
  const general = choices.funds.find((fund) => fund.general)?.id ?? "";
  const vendors = props.vendors.filter((one) => one.active || one.id === from?.vendor_id);
  const [head, setHead] = useState({
    vendor: from?.vendor_id ?? "",
    number: bill?.their_number ?? "",
    date: bill?.invoice_date ?? today(),
    due: bill?.due_on ?? "",
    narration: bill?.narration ?? "",
    total: bill?.total ?? "",
    rule: bill?.tds_rule ?? "",
    earlier: blank(bill?.tds_earlier ?? "0"),
    retention: blank(bill?.retention ?? "0"),
    retentionDue: bill?.retention_due_on ?? "",
    reverse: from?.reverse_charge ?? false,
    between: from?.between_states ?? false,
    resolution: from?.resolution ?? "",
  });
  const [file, setFile] = useState(bill?.file_id ? { id: bill.file_id, name: bill.file_name ?? "" } : null);
  const [rows, setRows] = useState<Row[]>(() =>
    from?.lines.length
      ? from.lines.map((line) => ({
          key: crypto.randomUUID(),
          account: line.account_id,
          fund: line.fund_id,
          amount: bill ? line.amount : "",
          rate: blank(line.gst_rate),
          claim: line.claim_gst,
          description: line.description ?? "",
          building: line.cost_centre_id ?? "",
        }))
      : [emptyRow(general)],
  );
  const directs = new Set(choices.funds.filter((fund) => fund.direct).map((fund) => fund.id));
  const filled = rows.filter((row) => row.account || row.amount.trim());
  const body: Input = {
    vendor_id: head.vendor,
    against_id: against,
    their_number: head.number.trim(),
    invoice_date: head.date,
    due_on: head.due || null,
    narration: head.narration.trim(),
    total: typedAmount(head.total),
    reverse_charge: head.reverse,
    between_states: head.between,
    tds_rule: head.rule || null,
    tds_earlier: typedAmount(head.earlier),
    retention: typedAmount(head.retention),
    retention_due_on: head.retentionDue || null,
    resolution: head.resolution.trim() || null,
    file_id: file?.id ?? null,
    lines: filled.map((row) => ({
      account_id: directs.has(row.fund) && !choices.assets.some((one) => one.id === row.account) ? null : row.account || null,
      fund_id: row.fund,
      amount: typedAmount(row.amount),
      gst_rate: row.rate.trim() || "0",
      claim_gst: row.claim,
      description: row.description.trim() || null,
      cost_centre_id: row.building || null,
    })),
  };
  // Once it is stored, another attempt changes that one and makes no second.
  const [stored, setStored] = useState(bill && { id: bill.id, version: bill.version });
  const keyFor = useKeyFor();
  const save = useChange<Bill, boolean>(
    (handIn) => async (api, path) => {
      const saved = stored
        ? await api.PUT(`${S}/vendor-bills/{bill_id}`, {
            params: { path: { ...path, bill_id: stored.id } },
            body: { ...body, version: stored.version },
          })
        : await api.POST(`${S}/vendor-bills`, { params: { path, header: keyFor(body) }, body });
      if (!saved.data) return saved;
      setStored({ id: saved.data.id, version: saved.data.version });
      return handIn
        ? api.POST(`${S}/vendor-bills/{bill_id}/submit`, { params: { path: { ...path, bill_id: saved.data.id } } })
        : saved;
    },
    (saved) => void navigate({ to: "/s/$societyId/vendor-bills/$billId", params: { societyId, billId: saved.id } }),
  );
  const text = useSettled(JSON.stringify(body));
  const asked = JSON.parse(text) as Input;
  const sensible =
    Boolean(asked.vendor_id) &&
    asked.invoice_date.length === 10 &&
    asked.lines.length > 0 &&
    [asked.total, ...asked.lines.flatMap((line) => [line.amount, line.gst_rate ?? "0"])].every((one) => AMOUNT.test(String(one)));
  const preview = useRead(
    ["expenses", "preview", text],
    (api, path) =>
      api.POST(`${S}/vendor-bills/preview`, {
        params: { path },
        // Neither text matters for the figures, and both may still be empty.
        body: { ...asked, their_number: asked.their_number || "1", narration: "Preview", bill_id: stored?.id ?? null },
      }),
    sensible,
  );
  const examined = sensible ? preview.data : undefined;
  const problems: Record<string, string> = save.isError ? fieldErrors(save.error) : {};
  for (const { field, code } of examined?.problems ?? []) problems[field.replace(/^body\./, "")] ??= code;
  const change = (part: Partial<typeof head>) => {
    save.reset();
    setHead({ ...head, ...part });
  };
  const input = (name: keyof typeof head, label: string, field: string, more: ComponentProps<"input"> & { help?: string } = {}) => {
    const { help, ...rest } = more;
    return (
      <Field label={label} error={problems[field]} {...(help ? { help } : {})}>
        {(given) => (
          <input
            {...given}
            maxLength={200}
            {...rest}
            value={String(head[name])}
            onChange={(event) => change({ [name]: event.target.value })}
          />
        )}
      </Field>
    );
  };
  const money = { inputMode: "decimal", autoComplete: "off", maxLength: 20 } as const;
  const usesRestricted = rows.some((row) => choices.funds.find((fund) => fund.id === row.fund)?.restricted);
  if (vendors.length === 0)
    return (
      <div className="empty">
        <h1>{m.vendorBills.add}</h1>
        <p>{m.vendorBills.noVendors}</p>
        <Link className="button main" to="/s/$societyId/vendors" params={{ societyId }}>
          {m.vendors.title}
        </Link>
      </div>
    );
  return (
    <>
      <Link to="/s/$societyId/vendor-bills" params={{ societyId }} className="back">
        {m.vendorBills.title}
      </Link>
      <h1>{bill ? m.vendorBills.edit : note ? m.vendorBills.addNote : m.vendorBills.add}</h1>
      {note && from && (
        <p className="lead">
          {m.vendorBills.against}: {m.vendorBills.of(from.vendor, bill ? from.their_number : from.their_number)}. {m.vendorBills.noteHelp}
        </p>
      )}
      <form
        onSubmit={(event) => {
          event.preventDefault();
          save.mutate(true);
        }}
      >
        <section className="panel">
          {!note && (
            <Field label={m.vendorBills.vendor} error={problems.vendor_id}>
              {(given) => (
                <select
                  {...given}
                  required
                  disabled={Boolean(stored)}
                  value={head.vendor}
                  onChange={(event) =>
                    change({
                      vendor: event.target.value,
                      rule: vendors.find((one) => one.id === event.target.value)?.tds_rule ?? "",
                    })
                  }
                >
                  <option value="">{m.vendorBills.chooseVendor}</option>
                  {vendors.map((one) => (
                    <option key={one.id} value={one.id}>
                      {one.name}
                    </option>
                  ))}
                </select>
              )}
            </Field>
          )}
          <div className="pair roomy">
            {input("number", m.vendorBills.theirNumber, "their_number", { required: true, maxLength: 60 })}
            {input("date", m.vendorBills.date, "invoice_date", { type: "date", required: true, max: today() })}
            {!note && input("due", m.vendorBills.due, "due_on", { type: "date", help: m.vendorBills.dueHelp })}
          </div>
          <div className="pair roomy">
            {input("narration", m.vendorBills.narration, "narration", { required: true })}
            {input("total", m.vendorBills.total, "total", { ...money, required: true, help: m.vendorBills.totalHelp })}
          </div>
          <FilePicker file={file} change={setFile} />
        </section>
        <h2>{m.vendorBills.lines}</h2>
        <Lines rows={rows} sent={filled} change={setRows} choices={choices} problems={problems} />
        <section className="panel spaced">
          <h2>{m.vendorBills.tax}</h2>
          {!note && (
            <>
              <div className="pair roomy">
                <Field label={m.vendorBills.tdsRule} error={problems.tds_rule}>
                  {(given) => (
                    <select {...given} value={head.rule} onChange={(event) => change({ rule: event.target.value })}>
                      {Object.entries(ruleOptions(choices)).map(([key, name]) => (
                        <option key={key} value={key}>
                          {name}
                        </option>
                      ))}
                    </select>
                  )}
                </Field>
                {head.rule &&
                  input("earlier", m.vendorBills.tdsEarlier, "tds_earlier", { ...money, help: m.vendorBills.tdsEarlierHelp })}
              </div>
              <div className="pair roomy">
                {input("retention", m.vendorBills.retention, "retention", money)}
                {(head.retention || head.retentionDue) &&
                  input("retentionDue", m.vendorBills.retentionDue, "retention_due_on", { type: "date" })}
              </div>
            </>
          )}
          <Tick label={m.vendorBills.reverse} on={head.reverse} change={(reverse) => change({ reverse })} />
          <Tick label={m.vendorBills.between} on={head.between} change={(between) => change({ between })} />
          {usesRestricted &&
            !note &&
            input("resolution", m.vendorBills.resolution, "resolution", { help: m.vendorBills.resolutionHelp })}
        </section>
        <div aria-live="polite">
          {!examined && <p className="quiet">{m.vendorBills.fillIn}</p>}
          {examined && <BillWarnings preview={examined} />}
          {examined && examined.second_reasons.length > 0 && <p className="notice warn">{whyTwo(examined.second_reasons)}</p>}
          {examined?.figures && !note && <BillFigures figures={examined.figures} />}
          {problems.total === "does_not_add_up" && <p className="field-error">{words.fields.does_not_add_up}</p>}
        </div>
        {save.isError && <Failure error={save.error} />}
        {save.error instanceof ApiError && problems.lines && <p className="field-error">{words.fields[problems.lines]}</p>}
        <div className="actions">
          <Button type="submit" look="main" busy={save.isPending}>
            {m.vendorBills.handIn}
          </Button>
          <Button
            busy={save.isPending}
            onClick={(event) => event.currentTarget.form?.reportValidity() && save.mutate(false)}
          >
            {m.vendorBills.save}
          </Button>
        </div>
      </form>
    </>
  );
}

function Tick({ label, on, change }: { label: ReactNode; on: boolean; change: (on: boolean) => void }) {
  return (
    <label className="tick">
      <input type="checkbox" checked={on} onChange={(event) => change(event.target.checked)} />
      {label}
    </label>
  );
}

/** Sends the file at once, so that saving the bill stays quick. It is attached on saving. */
function FilePicker(props: { file: { id: string; name: string } | null; change: (file: { id: string; name: string } | null) => void }) {
  const api = useApi();
  const path = { society_id: useSocietyId() };
  const send = useMutation({
    mutationFn: async (file: File) => ({ id: await uploadFile(api, path, file), name: file.name }),
    onSuccess: props.change,
  });
  if (props.file)
    return (
      <div className="field picked">
        <span className="quiet">{m.vendorBills.file}</span>
        <strong>{props.file.name}</strong>
        <Button onClick={() => props.change(null)}>{m.common.remove}</Button>
      </div>
    );
  const wrong = fieldErrors(send.error).file;
  return (
    <>
      <label className="file">
        <input
          type="file"
          accept={TAKEN_FILES}
          disabled={send.isPending}
          onChange={(event) => {
            const file = event.target.files?.[0];
            if (file) send.mutate(file);
          }}
        />
        {send.isPending ? m.vendorBills.sending : m.vendorBills.file}
        <span className="quiet under">{m.vendorBills.fileHelp}</span>
      </label>
      {wrong ? <p className="field-error">{words.fields[wrong] ?? words.fields.other}</p> : send.isError && <Failure error={send.error} />}
    </>
  );
}

function Lines(props: {
  rows: Row[];
  /** Those that are sent, in the order that the server counts them. */
  sent: Row[];
  change: (rows: Row[]) => void;
  choices: Choices;
  problems: Record<string, string>;
}) {
  const { rows, choices } = props;
  const id = useId();
  const set = (key: string, part: Partial<Row>) => props.change(rows.map((row) => (row.key === key ? { ...row, ...part } : row)));
  const direct = (fund: string) => choices.funds.find((one) => one.id === fund)?.direct ?? false;
  return (
    <>
      <div className="scroll">
        <table className="line-editor">
          <thead>
            <tr>
              <th scope="col">{m.vendorBills.account}</th>
              <th scope="col">{m.vendorBills.fund}</th>
              <th scope="col">{m.vendorBills.amount}</th>
              <th scope="col">{m.vendorBills.gstRate}</th>
              <td />
            </tr>
          </thead>
          <tbody>
            {rows.map((row, number) => {
              const at = `lines.${props.sent.indexOf(row)}.`;
              const wrong = Object.entries(props.problems).filter(([name]) => name.startsWith(at));
              const cell = (field: string, label: string) => ({
                "aria-label": m.vendorBills.line(label, number + 1),
                "aria-invalid": Boolean(props.problems[at + field]),
                "aria-describedby": wrong.length ? `${id}-${row.key}` : undefined,
              });
              return (
                <tr key={row.key}>
                  <td>
                    <select
                      {...cell("account_id", m.vendorBills.account)}
                      value={direct(row.fund) && !choices.assets.some((one) => one.id === row.account) ? "" : row.account}
                      onChange={(event) => set(row.key, { account: event.target.value })}
                    >
                      <option value="">{direct(row.fund) ? m.vendorBills.direct : m.vendorBills.chooseAccount}</option>
                      {(direct(row.fund) ? (["assets"] as const) : (["expenses", "assets"] as const)).map((kind) => (
                        <optgroup key={kind} label={m.vendorBills.accountKinds[kind]}>
                          {choices[kind].map((account) => (
                            <option key={account.id} value={account.id}>
                              {account.code} {account.name}
                            </option>
                          ))}
                        </optgroup>
                      ))}
                    </select>
                    {choices.buildings.length > 1 && (
                      <select
                        {...cell("cost_centre_id", m.vendorBills.building)}
                        value={row.building}
                        onChange={(event) => set(row.key, { building: event.target.value })}
                      >
                        <option value="">{m.buildings.whole}</option>
                        {Object.entries(named(choices.buildings)).map(([key, name]) => (
                          <option key={key} value={key}>
                            {name}
                          </option>
                        ))}
                      </select>
                    )}
                    {wrong.length > 0 && (
                      <p id={`${id}-${row.key}`} className="field-error">
                        {[...new Set(wrong.map(([, code]) => words.fields[code] ?? words.fields.other))].join(". ")}
                      </p>
                    )}
                  </td>
                  <td>
                    <select {...cell("fund_id", m.vendorBills.fund)} value={row.fund} onChange={(event) => set(row.key, { fund: event.target.value })}>
                      {choices.funds.map((fund) => (
                        <option key={fund.id} value={fund.id}>
                          {fund.name}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td>
                    <input
                      {...cell("amount", m.vendorBills.amount)}
                      className="figure"
                      inputMode="decimal"
                      autoComplete="off"
                      maxLength={20}
                      value={row.amount}
                      onChange={(event) => set(row.key, { amount: event.target.value })}
                    />
                  </td>
                  <td>
                    <input
                      {...cell("gst_rate", m.vendorBills.gstRate)}
                      className="figure"
                      inputMode="decimal"
                      autoComplete="off"
                      maxLength={5}
                      value={row.rate}
                      onChange={(event) => set(row.key, { rate: event.target.value })}
                    />
                    {row.rate.trim() && !isNothing(row.rate) && (
                      <Tick label={m.vendorBills.claim} on={row.claim} change={(claim) => set(row.key, { claim })} />
                    )}
                  </td>
                  <td>
                    {rows.length > 1 && (
                      <button
                        type="button"
                        className="as-link"
                        aria-label={m.vendorBills.removeLine(number + 1)}
                        onClick={() => props.change(rows.filter((one) => one.key !== row.key))}
                      >
                        {m.common.remove}
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {rows.some((row) => row.claim) && <p className="quiet">{m.vendorBills.claimHelp}</p>}
      <Button onClick={() => props.change([...rows, emptyRow(rows.at(-1)?.fund ?? "")])}>{m.vendorBills.addLine}</Button>
    </>
  );
}
