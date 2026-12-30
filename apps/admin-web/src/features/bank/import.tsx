import type { Schemas } from "@hsp/api-client";
import { formatDay, formatMoney } from "@hsp/domain";
import { Button, Failure, Loading } from "@hsp/ui-web";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { S, useChange, useSocietyId } from "../../app/api";
import { entry, Pick, Text } from "../../app/form";
import { m } from "../../i18n";
import { Figure, typedAmount } from "../books/shared";
import { type Broken, BrokenFile, readStatement } from "../cells";
import { useBankAccount } from "./shared";

type Check = Schemas["StatementCheck"];
type Problem = Schemas["FileProblemView"];
type Layout = Schemas["StatementLayout-Input"];
type Settings = Omit<Schemas["StatementInput"], "rows">;

const COLUMNS = ["day", "description", "reference", "money_out", "money_in", "amount", "direction", "balance"] as const;

export function ImportStatementPage({ accountId }: { accountId: string }) {
  const params = { societyId: useSocietyId(), accountId };
  const account = useBankAccount(accountId);
  const [file, setFile] = useState<{ name: string; rows: string[][] } | null>(null);
  const [broken, setBroken] = useState<Broken | null>(null);
  const [settings, setSettings] = useState<Settings>({});
  const check = useChange<Check, Schemas["StatementInput"]>(
    (body) => (api, path) =>
      api.POST(`${S}/bank-accounts/{account_id}/statement-check`, { params: { path: { ...path, account_id: accountId } }, body }),
  );
  const save = useChange<Schemas["StatementImported"], Schemas["StatementImport"]>(
    (body) => (api, path) =>
      api.POST(`${S}/bank-accounts/{account_id}/statements`, { params: { path: { ...path, account_id: accountId } }, body }),
  );
  if (account.isPending) return <Loading />;
  if (account.isError) return <Failure error={account.error} />;
  const look = (rows: string[][], next: Settings) => {
    setSettings(next);
    save.reset();
    check.mutate({ rows, ...next });
  };
  const found = check.data;
  const fine = found && found.problems.length === 0;
  return (
    <>
      <Link to="/s/$societyId/bank/$accountId" params={params} className="back">
        {account.data.name}
      </Link>
      <h1>{m.bankFile.title}</h1>
      {save.data ? (
        <section className="panel">
          <h2>{m.bankFile.done(save.data.statement.added)}</h2>
          <p>{m.bankFile.doneMatched(save.data.matched)}</p>
          <div className="actions">
            <Link className="button main" to="/s/$societyId/bank/$accountId" params={params}>
              {m.bankFile.goOn}
            </Link>
          </div>
        </section>
      ) : (
        <>
          <p className="lead">{m.bankFile.lead}</p>
          <section className="panel">
            <label className="file">
              <span>{file ? file.name : m.bankFile.noFile}</span>
              <input
                type="file"
                accept=".xlsx,.xls,.csv,.txt,text/csv"
                aria-label={m.bankFile.choose}
                onChange={(event) => {
                  const chosen = event.target.files?.[0];
                  // The same file can be chosen again after a correction.
                  event.target.value = "";
                  if (!chosen) return;
                  setBroken(null);
                  setFile(null);
                  check.reset();
                  void readStatement(chosen).then(
                    (rows) => {
                      setFile({ name: chosen.name, rows });
                      look(rows, {});
                    },
                    (error: unknown) => setBroken(error instanceof BrokenFile ? error.why : "unreadable"),
                  );
                }}
              />
            </label>
            <p className="quiet">{m.bankFile.chooseHelp}</p>
            {broken && (
              <p className="notice bad" role="alert">
                {m.bankFile.broken[broken]}
              </p>
            )}
            {check.isPending && <Loading />}
            {check.isError && <Failure error={check.error} />}
            {save.isError && <Failure error={save.error} />}
            {found && !fine && (
              <div className="notice bad" role="alert">
                {found.problems.map((problem, place) => (
                  <p key={place}>{explain(problem)}</p>
                ))}
              </div>
            )}
          </section>
          {found && file && (
            <SettingsForm
              key={JSON.stringify(found.layout)}
              found={found}
              settings={settings}
              busy={check.isPending}
              look={(next) => look(file.rows, next)}
            />
          )}
          {found && file && fine && (
            <Preview found={found}>
              <Button look="main" busy={save.isPending} onClick={() => save.mutate({ rows: file.rows, ...settings, file_name: file.name.slice(0, 200) })}>
                {m.bankFile.save}
              </Button>
            </Preview>
          )}
        </>
      )}
    </>
  );
}

/** The server says what is wrong with codes and facts. */
function explain({ code, row, detail }: Problem): string {
  const [first = "", second = ""] = (detail ?? "").split(" ");
  switch (code) {
    case "not_an_amount":
      return m.bankFile.notAnAmount(row ?? 0, detail ?? "");
    case "balance_breaks":
      return m.bankFile.balanceBreaks(row ?? 0);
    case "does_not_add_up":
      return m.bankFile.doesNotAddUp;
    case "span_too_short":
      return m.bankFile.spanTooShort;
    case "before_books":
      return first ? m.bankFile.beforeBooks(formatDay(first)) : m.bankFile.noBooks;
    case "reconciled":
      return m.bankFile.reconciled(formatDay(first));
    case "before_start":
      return m.bankFile.beforeStart(formatDay(first));
    case "overlap_differs":
      return m.bankFile.overlapDiffers(formatDay(first), formatDay(second));
    case "gap":
      return m.bankFile.gap(formatDay(first));
    default:
      return m.bankFile.problem[code] ?? m.fields.other!;
  }
}

/** Only what this file needs is open. The rest can be opened. */
function SettingsForm(props: { found: Check; settings: Settings; busy: boolean; look: (next: Settings) => void }) {
  const { found, settings } = props;
  const code = found.problems[0]?.code;
  const unknown = code === "columns_unknown";
  const balances = settings.opening != null || code === "balances_needed" || code === "does_not_add_up";
  const span = found.from_on && found.until_on;
  const titles = Object.fromEntries([["", m.bankFile.notThere], ...found.titles.filter(Boolean).map((one) => [one, one])]) as Record<
    string,
    string
  >;
  const read = (values: FormData): Settings => {
    const layout = Object.fromEntries(COLUMNS.map((name) => [name, entry(values, name)])) as Layout & Record<string, string | null>;
    const amount = (name: string) => {
      const typed = entry(values, name);
      return typed === null ? null : typedAmount(typed);
    };
    return {
      layout: layout.day && layout.description ? layout : null,
      opening: amount("opening"),
      closing: amount("closing"),
      from_on: entry(values, "from_on"),
      until_on: entry(values, "until_on"),
    };
  };
  return (
    <form
      className="panel"
      onSubmit={(event) => {
        event.preventDefault();
        props.look(read(new FormData(event.currentTarget)));
      }}
    >
      {balances && (
        <div className="pair roomy">
          <Text name="opening" label={m.bankFile.opening} inputMode="decimal" required maxLength={20} defaultValue={settings.opening ?? ""} />
          <Text name="closing" label={m.bankFile.closingLabel} inputMode="decimal" required maxLength={20} defaultValue={settings.closing ?? ""} />
        </div>
      )}
      {span && (
        <>
          <div className="pair roomy" key={`${found.from_on}${found.until_on}`}>
            <Text name="from_on" label={m.bankFile.from} type="date" required defaultValue={found.from_on!} />
            <Text name="until_on" label={m.bankFile.until} type="date" required defaultValue={found.until_on!} />
          </div>
          <p className="quiet">{m.bankFile.spanHelp}</p>
        </>
      )}
      <details open={unknown}>
        <summary>{unknown ? m.bankFile.columns : m.bankFile.changeColumns}</summary>
        <p className="quiet">{m.bankFile.columnHelp}</p>
        <div className="pair roomy">
          {COLUMNS.map((name) => (
            <Pick
              key={name}
              name={name}
              label={m.bankFile.column[name]}
              options={titles}
              defaultValue={found.layout?.[name] ?? ""}
              required={name === "day" || name === "description"}
            />
          ))}
        </div>
      </details>
      <Button type="submit" busy={props.busy}>
        {m.bankFile.check}
      </Button>
    </form>
  );
}

function Preview({ found, children }: { found: Check; children: React.ReactNode }) {
  return (
    <section className="panel">
      <h2>{m.bankFile.found(found.line_count, found.new_count)}</h2>
      <dl className="counts">
        <div>
          <dt>{m.bankFile.opening}</dt>
          <dd>{formatMoney(found.opening!)}</dd>
        </div>
        <div>
          <dt>{m.bankFile.closingLabel}</dt>
          <dd>{formatMoney(found.closing!)}</dd>
        </div>
      </dl>
      {found.skipped > 0 && <p className="quiet spaced">{m.bankFile.skipped(found.skipped)}</p>}
      <div className="preview-table spaced" tabIndex={0} role="region" aria-label={m.bankFile.firstLines}>
        <table className="figures-table close">
          <caption>{m.bankFile.firstLines}</caption>
          <thead>
            <tr>
              <th scope="col">{m.bankFile.column.day}</th>
              <th scope="col">{m.bankFile.column.description}</th>
              <th scope="col" className="figure">
                {m.bankFile.column.money_out}
              </th>
              <th scope="col" className="figure">
                {m.bankFile.column.money_in}
              </th>
              <th scope="col" className="figure">
                {m.bankFile.column.balance}
              </th>
            </tr>
          </thead>
          <tbody>
            {found.lines.map((line, place) => (
              <tr key={place} className={line.known ? "past" : ""}>
                <td className="nowrap">{formatDay(line.on)}</td>
                <th scope="row">
                  {line.description}
                  <span className="quiet under">{[line.reference, line.known && m.bankFile.known].filter(Boolean).join(" · ")}</span>
                </th>
                <Figure of={line.amount.startsWith("-") ? line.amount.slice(1) : "0.00"} blank />
                <Figure of={line.amount.startsWith("-") ? "0.00" : line.amount} blank />
                {line.balance ? <Figure of={line.balance} /> : <td />}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="actions">{children}</div>
    </section>
  );
}
