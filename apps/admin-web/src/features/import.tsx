import type { Schemas } from "@hsp/api-client";
import { ApiError, fieldErrors } from "@hsp/domain";
import { Button, Failure } from "@hsp/ui-web";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { useSocietyId } from "../app/api";
import { S, useChange } from "../app/calls";
import { m } from "../i18n";
import { COLUMNS, readSheet, type Sheet, TEMPLATE } from "./csv";

type Result = Schemas["ImportView"];
const MOST = 2000;

export function ImportPage() {
  const params = { societyId: useSocietyId() };
  const [file, setFile] = useState<{ name: string; sheet: Sheet; key: string } | null>(null);
  const send = useChange<Result, boolean>((dry_run) => (api, path) =>
    api.POST(`${S}/register-imports`, {
      params: { path, header: { "idempotency-key": `${file!.key}-${dry_run ? "check" : "save"}` } },
      body: { dry_run, rows: file!.sheet.rows },
    }),
  );
  const sheet = file?.sheet;
  const unreadable = sheet && (sheet.missing.length > 0 || sheet.rows.length === 0 || sheet.rows.length > MOST);
  const refused = send.error instanceof ApiError && send.error.code === "request.invalid";
  return (
    <>
      <Link to="/s/$societyId/registers" params={params} className="back">
        {m.registers.title}
      </Link>
      <h1>{m.import.title}</h1>
      <p className="lead">{m.import.intro}</p>
      {send.data?.saved ? (
        <section className="panel">
          <h2>{m.import.saved}</h2>
          <Counts result={send.data} />
          <div className="actions">
            <Link className="button main" to="/s/$societyId/buildings" params={params}>
              {m.import.look}
            </Link>
            <Link className="button plain" to="/s/$societyId/registers" params={params}>
              {m.import.compare}
            </Link>
          </div>
        </section>
      ) : (
        <>
          <section className="panel">
            <h2>{m.import.prepare}</h2>
            <p>{m.import.prepareHelp}</p>
            <a
              className="button plain"
              download="register.csv"
              href={`data:text/csv;charset=utf-8,${encodeURIComponent(`\uFEFF${TEMPLATE}`)}`}
            >
              {m.import.template}
            </a>
          </section>
          <section className="panel">
            <h2>{m.import.choose}</h2>
            <label className="file">
              <span>{file ? file.name : m.import.noFile}</span>
              <input
                type="file"
                accept=".csv,text/csv"
                aria-label={m.import.choose}
                onChange={(event) => {
                  const chosen = event.target.files?.[0];
                  // The same file can be chosen again after a correction.
                  event.target.value = "";
                  if (!chosen) return;
                  send.reset();
                  void chosen
                    .text()
                    .then((text) => setFile({ name: chosen.name, sheet: readSheet(text), key: crypto.randomUUID() }));
                }}
              />
            </label>
            {sheet && sheet.unknown.length > 0 && (
              <p className="notice warn">{m.import.unknown(sheet.unknown.join(", "))}</p>
            )}
            {sheet && sheet.missing.length > 0 && (
              <p className="notice bad" role="alert">
                {m.import.missing(sheet.missing.join(", "))}
              </p>
            )}
            {sheet && !unreadable && <p role="status">{m.import.read(sheet.rows.length)}</p>}
            {sheet && sheet.missing.length === 0 && unreadable && (
              <p className="notice bad" role="alert">
                {sheet.rows.length ? m.import.tooMany(MOST) : m.import.empty}
              </p>
            )}
            {send.isError && !refused && <Failure error={send.error} />}
            {refused && sheet && <Problems sheet={sheet} fields={fieldErrors(send.error)} />}
            {send.data && (
              <>
                <h3>{m.import.fine}</h3>
                <Counts result={send.data} />
              </>
            )}
            {sheet && !unreadable && !refused && (
              <div className="actions">
                {send.data ? (
                  <Button look="main" busy={send.isPending} onClick={() => send.mutate(false)}>
                    {m.import.save}
                  </Button>
                ) : (
                  <Button look="main" busy={send.isPending} onClick={() => send.mutate(true)}>
                    {m.import.check}
                  </Button>
                )}
              </div>
            )}
          </section>
        </>
      )}
    </>
  );
}

function Counts({ result }: { result: Result }) {
  return (
    <dl className="counts">
      {(Object.keys(m.import.counts) as (keyof typeof m.import.counts)[]).map((key) => (
        <div key={key}>
          <dt>{m.import.counts[key]}</dt>
          <dd>{result[key]}</dd>
        </div>
      ))}
      {result.new_buildings.length > 0 && (
        <div>
          <dt>{m.import.newBuildings}</dt>
          <dd>{result.new_buildings.join(", ")}</dd>
        </div>
      )}
    </dl>
  );
}

/** The server names a row by its place in the request. People know its line in the spreadsheet. */
function Problems({ sheet, fields }: { sheet: Sheet; fields: Record<string, string> }) {
  const found = Object.entries(fields)
    .map(([field, code]) => {
      const [, place, column] = /^rows\.(\d+)\.?(.*)$/.exec(field) ?? [];
      return { place: Number(place), column, code };
    })
    .filter(({ place }) => !Number.isNaN(place))
    .sort((a, b) => a.place - b.place);
  return (
    <div role="alert">
      <p className="notice bad">{m.import.wrong(found.length)}</p>
      <table>
        <thead>
          <tr>
            <th>{m.import.line}</th>
            <th>{m.import.who}</th>
            <th>{m.import.column}</th>
            <th>{m.import.problem}</th>
          </tr>
        </thead>
        <tbody>
          {found.map(({ place, column, code }) => (
            <tr key={`${place}${column}`}>
              <th data-label={m.import.line}>{sheet.lines[place]}</th>
              <td data-label={m.import.who}>
                {[sheet.rows[place]?.flat, sheet.rows[place]?.name].filter(Boolean).join(", ")}
              </td>
              <td data-label={m.import.column}>{COLUMNS[column as keyof typeof COLUMNS] ?? ""}</td>
              <td data-label={m.import.problem}>{m.fields[code] ?? m.fields.other}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
