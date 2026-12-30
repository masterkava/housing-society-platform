import type { Schemas } from "@hsp/api-client";
import { ApiError, fieldErrors, formatMoney, isNothing } from "@hsp/domain";
import { Button, Failure, Loading } from "@hsp/ui-web";
import { Link } from "@tanstack/react-router";
import { useMemo, useState } from "react";

import { S, useChange, useMay, useSocietyId } from "../../app/api";
import { m } from "../../i18n";
import { type Broken, BrokenFile, type CellTable, readTables } from "../cells";
import { type AreaKind, COLUMNS, type Column } from "./columns";
import { PEOPLE_TEMPLATE } from "./example";
import { corrected, likelyTable, type Line, missingIn, type Plan, planFor, type Reading, readList } from "./read";

type Result = Schemas["ImportView"];
type Body = Schemas["ImportInput"];
const MOST = 2000;

interface Chosen {
  name: string;
  tables: CellTable[];
  table: number;
  plan: Plan;
  /** What somebody typed on this page, by the id of the line and the field. */
  typed: Record<string, Record<string, string>>;
  /** Flats that stay out, in small letters. */
  without: string[];
  building: string;
}

const start = (name: string, tables: CellTable[], table = likelyTable(tables)): Chosen => ({
  name,
  tables,
  table,
  plan: planFor(tables[table]!.rows),
  typed: {},
  without: [],
  building: "",
});

/** The rows for the server, after everything that was decided on this page. */
function linesOf(chosen: Chosen, reading: Reading): Line[] {
  return reading.lines
    .filter(({ row }) => !chosen.building || row.building === chosen.building)
    .map((line) => {
      const typed = Object.entries(chosen.typed[line.id] ?? {});
      if (typed.length === 0) return line;
      const values = typed.map(([field, text]) => [field, corrected(field, text.trim())] as const);
      const row = { ...line.row, ...Object.fromEntries(values) };
      return { ...line, row: Object.fromEntries(Object.entries(row).filter(([, value]) => value !== "")) as Line["row"] };
    })
    .filter(({ row }) => !chosen.without.includes((row.flat ?? "").toLowerCase()));
}

const bodyOf = (chosen: Chosen, lines: Line[]): Omit<Body, "dry_run"> => ({
  area_kind: chosen.plan.meanings.includes("area") ? chosen.plan.areaKind : null,
  rows: lines.map(({ row }) => row),
});

const needsAreaKind = ({ plan }: Chosen) => plan.meanings.includes("area") && !plan.areaKind;

export function ImportPage() {
  const params = { societyId: useSocietyId() };
  const [chosen, setChosen] = useState<Chosen | null>(null);
  const [broken, setBroken] = useState<Broken | null>(null);
  const reading = useMemo(
    () => (chosen && missingIn(chosen.plan).length === 0 ? readList(chosen.tables[chosen.table]!, chosen.plan) : null),
    [chosen],
  );
  const lines = useMemo(() => (chosen && reading ? linesOf(chosen, reading) : []), [chosen, reading]);
  const send = useChange<Result, { body: Body; key: string }>(({ body, key }) => (api, path) =>
    api.POST(`${S}/register-imports`, {
      params: { path, header: { "idempotency-key": `${key}-${body.dry_run ? "check" : "save"}` } },
      body,
    }),
  );
  /** Every change is checked at once, so that nobody has to look for a button. */
  const look = (next: Chosen) => {
    setChosen(next);
    send.reset();
    if (missingIn(next.plan).length > 0 || needsAreaKind(next)) return;
    const found = linesOf(next, readList(next.tables[next.table]!, next.plan));
    if (found.length === 0 || found.length > MOST) return;
    send.mutate({ body: { dry_run: true, ...bodyOf(next, found) }, key: crypto.randomUUID() });
  };
  const change = (plan: Partial<Plan>) => chosen && look({ ...chosen, plan: { ...chosen.plan, ...plan } });
  const checked = send.data && !send.data.saved ? send.data : null;
  const saving = send.isPending && !send.variables.body.dry_run;
  const refused = send.error instanceof ApiError && send.error.code === "request.invalid";
  return (
    <>
      <Link to="/s/$societyId/registers" params={params} className="back">
        {m.registers.title}
      </Link>
      <h1>{m.import.title}</h1>
      <p className="lead">{m.import.intro}</p>
      {send.data?.saved ? (
        <Saved result={send.data} />
      ) : (
        <>
          <section className="panel">
            <label className="file">
              <span>{chosen ? chosen.name : m.import.noFile}</span>
              <input
                type="file"
                accept=".xlsx,.xls,.csv,.txt,text/csv"
                aria-label={m.import.choose}
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  // The same file can be chosen again after a correction.
                  event.target.value = "";
                  if (!file) return;
                  setBroken(null);
                  setChosen(null);
                  send.reset();
                  void readTables(file).then(
                    (tables) => look(start(file.name, tables)),
                    (error: unknown) => setBroken(error instanceof BrokenFile ? error.why : "unreadable"),
                  );
                }}
              />
            </label>
            <p className="quiet">{m.import.chooseHelp}</p>
            {broken && (
              <p className="notice bad" role="alert">
                {m.import.broken[broken]}
              </p>
            )}
            {!chosen && <Examples />}
            {chosen && <Columns key={`${chosen.name}${chosen.table}${chosen.plan.head}`} chosen={chosen} look={look} change={change} />}
          </section>
          {chosen && reading && (
            <>
              <Questions chosen={chosen} reading={reading} count={lines.length} look={look} change={change} />
              {reading.lines.length === 0 && (
                <p className="notice bad" role="alert">
                  {m.import.empty}
                </p>
              )}
              {reading.lines.length > 0 && lines.length === 0 && <p className="notice warn">{m.import.nothingLeft}</p>}
              {send.isPending && !saving && (
                <>
                  <p className="quiet">{m.import.checking}</p>
                  <Loading />
                </>
              )}
              {send.isError && !refused && <Failure error={send.error} retry={() => look(chosen)} />}
              {refused && (
                <Problems
                  key={send.submittedAt}
                  chosen={chosen}
                  lines={lines}
                  fields={fieldErrors(send.error)}
                  look={look}
                />
              )}
              {(checked || saving) && (
                <section className="panel">
                  <h2>{m.import.fine}</h2>
                  {checked && <Counts result={checked} />}
                  <div className="actions">
                    <Button
                      look="main"
                      busy={send.isPending}
                      onClick={() =>
                        send.mutate({ body: { ...send.variables!.body, dry_run: false }, key: send.variables!.key })
                      }
                    >
                      {m.import.save}
                    </Button>
                  </div>
                </section>
              )}
              {lines.length > 0 && <Preview lines={lines} />}
            </>
          )}
        </>
      )}
    </>
  );
}

function Examples() {
  return (
    <details>
      <summary>{m.import.examples}</summary>
      <div className="row-actions">
        <a className="button plain" download href="/society-list-example.xlsx">
          {m.import.template}
        </a>
        <a
          className="button plain"
          download="society-list-people.csv"
          href={`data:text/csv;charset=utf-8,${encodeURIComponent(`\uFEFF${PEOPLE_TEMPLATE}`)}`}
        >
          {m.import.templatePeople}
        </a>
      </div>
      <p className="quiet spaced">{m.import.templateHelp}</p>
    </details>
  );
}

interface Deciding {
  chosen: Chosen;
  look: (next: Chosen) => void;
  change: (plan: Partial<Plan>) => void;
}

/** What somebody sees in Excel above the column. */
const letterOf = (place: number): string =>
  (place >= 26 ? letterOf(Math.floor(place / 26) - 1) : "") + String.fromCharCode(65 + (place % 26));

function Columns({ chosen, look, change }: Deciding) {
  const { plan, tables, table } = chosen;
  const { rows } = tables[table]!;
  const missing = missingIn(plan);
  // Stays open while somebody works in it, although the last needed column is found.
  const [open, setOpen] = useState(missing.length > 0);
  const name = (column: Column) =>
    column === "name" && plan.meanings.includes("part") ? m.import.nameOfPerson : m.import.column[column];
  const shown = plan.meanings
    .map((meaning, place) => ({
      meaning,
      place,
      title: rows[plan.head]?.[place] ?? "",
      samples: [...new Set(rows.slice(plan.head + 1).map((row) => row[place]).filter(Boolean))].slice(0, 3),
    }))
    .filter(({ title, samples }) => title || samples.length > 0);
  return (
    <>
      {tables.length > 1 && (
        <label className="picked-line">
          {m.import.sheet}
          <select value={table} onChange={(event) => look(start(chosen.name, tables, Number(event.target.value)))}>
            {tables.map((one, place) => (
              <option key={place} value={place}>
                {one.name}
              </option>
            ))}
          </select>
        </label>
      )}
      {missing.length > 0 && (
        <p className="notice bad" role="alert">
          {m.import.columnsNeeded(missing.map((column) => m.import.column[column]).join(", "))}
        </p>
      )}
      <details open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
        <summary>{m.import.understood(plan.meanings.filter(Boolean).length, shown.length)}</summary>
        <label className="picked-line">
          {m.import.head}
          <select
            value={plan.head}
            onChange={(event) => look({ ...chosen, typed: {}, plan: planFor(rows, Number(event.target.value)) })}
          >
            {rows.slice(0, 30).map(
              (row, place) =>
                row.some(Boolean) && (
                  <option key={place} value={place}>
                    {m.import.headLine(place + 1, row.filter(Boolean).slice(0, 4).join(", ").slice(0, 60))}
                  </option>
                ),
            )}
          </select>
        </label>
        <table className="columns-table">
          <thead>
            <tr>
              <th scope="col">{m.import.titleInFile}</th>
              <th scope="col">{m.import.samples}</th>
              <th scope="col">{m.import.meaning}</th>
            </tr>
          </thead>
          <tbody>
            {shown.map(({ meaning, place, title, samples }) => {
              const called = title.replace(/\s+/g, " ") || m.import.untitled(letterOf(place));
              return (
                <tr key={place}>
                  <th scope="row" data-label={m.import.titleInFile}>
                    {called}
                  </th>
                  <td data-label={m.import.samples} className="quiet">
                    {samples.join(" · ").slice(0, 80)}
                  </td>
                  <td data-label={m.import.meaning}>
                    <select
                      aria-label={m.import.meaningOf(called)}
                      value={meaning ?? ""}
                      onChange={(event) => {
                        const wanted = (event.target.value || null) as Column | null;
                        // One meaning belongs to one column, so the other one loses it.
                        const meanings = plan.meanings.map((one, at) => (at === place ? wanted : one === wanted ? null : one));
                        change({ meanings });
                      }}
                    >
                      <option value="">{m.import.notUsed}</option>
                      {(Object.keys(COLUMNS) as Column[]).map((column) => (
                        <option key={column} value={column}>
                          {name(column)}
                        </option>
                      ))}
                    </select>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </details>
    </>
  );
}

const listed = (names: (string | number)[], most = 8) =>
  names.length > most ? m.import.andMore(names.slice(0, most).join(", "), names.length - most) : names.join(", ");

function Questions({ chosen, reading, count, look, change }: Deciding & { reading: Reading; count: number }) {
  const { plan } = chosen;
  const { facts, skipped } = reading;
  const buildings = [...new Set(reading.lines.map(({ row }) => row.building).filter((name) => name != null))];
  const tooMany = count > MOST;
  const notes = [
    skipped.length > 0 && m.import.notes.skipped(listed(skipped)),
    facts.secondNumbers.length > 0 && m.import.notes.second(listed(facts.secondNumbers)),
    facts.letWithoutTenant.length > 0 && m.import.notes.noTenant(listed(facts.letWithoutTenant)),
    facts.withoutShares > 0 && m.import.notes.withoutShares(facts.withoutShares),
    facts.minus > 0 && m.import.notes.minus(facts.minus),
  ].filter((note) => note !== false);
  const area = plan.meanings.includes("area");
  const asks = area || facts.wing || facts.joined.length > 0 || facts.unsaid > 0 || tooMany || chosen.building;
  if (!asks && notes.length === 0 && chosen.without.length === 0) return null;
  return (
    <section className="panel">
      <h2>{m.import.questions}</h2>
      {tooMany && (
        <p className="notice bad" role="alert">
          {m.import.tooMany(MOST)}
        </p>
      )}
      {(tooMany || chosen.building) && buildings.length > 1 && (
        <label className="picked-line">
          {m.import.onlyBuilding}
          <select value={chosen.building} onChange={(event) => look({ ...chosen, building: event.target.value })}>
            <option value="">{m.import.everything}</option>
            {buildings.map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        </label>
      )}
      {area && (
        <>
          <div className="pair roomy">
            <label className="picked-line">
              {m.import.areaKind}
              <select
                value={plan.areaKind ?? ""}
                aria-invalid={!plan.areaKind}
                onChange={(event) => change({ areaKind: (event.target.value || null) as AreaKind | null })}
              >
                {Object.entries(m.import.areaKinds).map(([kind, text]) => (
                  <option key={kind} value={kind}>
                    {text}
                  </option>
                ))}
              </select>
            </label>
            <label className="picked-line">
              {m.import.areaIn}
              <select value={plan.metres ? "metres" : "feet"} onChange={(event) => change({ metres: event.target.value === "metres" })}>
                {Object.entries(m.import.areaUnits).map(([unit, text]) => (
                  <option key={unit} value={unit}>
                    {text}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {!plan.areaKind && <p className="field-error">{m.import.areaHelp}</p>}
        </>
      )}
      {facts.wing && (
        <Tick checked={plan.withWing} change={(withWing) => change({ withWing })}>
          {m.import.withWing(...facts.wing)}
        </Tick>
      )}
      {facts.joined.length > 0 && (
        <Tick
          checked={plan.splitNames}
          change={(splitNames) => change({ splitNames })}
          help={listed(facts.joined.map((name) => `“${name.replace(/\n/g, " ")}”`), 3)}
        >
          {m.import.split(facts.joined.length)}
        </Tick>
      )}
      {facts.unsaid > 0 && (
        <Tick
          checked={plan.ownerLivesThere}
          change={(ownerLivesThere) => change({ ownerLivesThere })}
          help={m.import.ownerLivesHelp}
        >
          {m.import.ownerLives(facts.unsaid)}
        </Tick>
      )}
      {notes.length > 0 && (
        <ul className="plain-list quiet">
          {notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      )}
      {chosen.without.length > 0 && (
        <p className="quiet">
          {m.import.notes.leftOut(listed(chosen.without.map((flat) => flat.toUpperCase())))}{" "}
          <button type="button" className="as-link" onClick={() => look({ ...chosen, without: [] })}>
            {m.import.putBack}
          </button>
        </p>
      )}
    </section>
  );
}

function Tick(props: { checked: boolean; change: (checked: boolean) => void; help?: string; children: string }) {
  return (
    <>
      <label className="tick">
        <input type="checkbox" checked={props.checked} onChange={(event) => props.change(event.target.checked)} />
        {props.children}
      </label>
      {props.help && <p className="quiet under-tick">{props.help}</p>}
    </>
  );
}

function Counts({ result }: { result: Result }) {
  const dues = result.flats_owing > 0 || result.flats_in_advance > 0;
  return (
    <>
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
      {dues && (
        <>
          <dl className="counts of-dues">
            {result.flats_owing > 0 && (
              <div>
                <dt>{m.import.owed(result.flats_owing)}</dt>
                <dd>{formatMoney(result.owed)}</dd>
              </div>
            )}
            {!isNothing(result.interest_owed) && (
              <div>
                <dt>{m.import.interestOwed}</dt>
                <dd>{formatMoney(result.interest_owed)}</dd>
              </div>
            )}
            {result.flats_in_advance > 0 && (
              <div>
                <dt>{m.import.paidInAdvance(result.flats_in_advance)}</dt>
                <dd>{formatMoney(result.paid_in_advance)}</dd>
              </div>
            )}
          </dl>
          {!result.saved && <p className="quiet spaced">{m.import.compareTotal}</p>}
        </>
      )}
    </>
  );
}

function Saved({ result }: { result: Result }) {
  const params = { societyId: useSocietyId() };
  const seesBooks = useMay("accounting.journal.read");
  const dues = result.flats_owing > 0 || result.flats_in_advance > 0;
  return (
    <section className="panel">
      <h2 role="status">{m.import.saved}</h2>
      <Counts result={result} />
      {dues && <p className="notice warn spaced">{m.import.duesWait}</p>}
      <div className="actions">
        <Link className="button main" to="/s/$societyId/buildings" params={params}>
          {m.import.look}
        </Link>
        <Link className="button plain" to="/s/$societyId/registers" params={params}>
          {m.import.compare}
        </Link>
        {dues && seesBooks && (
          <Link className="button plain" to="/s/$societyId/books/opening" params={params}>
            {m.import.toOpening}
          </Link>
        )}
      </div>
    </section>
  );
}

const PREVIEW = 12;

/** Flat by flat, because that is how people know their society. */
function Preview({ lines }: { lines: Line[] }) {
  const flats = new Map<string, Line["row"][]>();
  for (const { row } of lines) {
    const key = (row.flat ?? "").toLowerCase();
    const known = flats.get(key);
    if (known) known.push(row);
    else if (flats.size < PREVIEW) flats.set(key, [row]);
  }
  const said = (rows: Line["row"][], field: "area" | "arrears" | "arrears_interest" | "advance") =>
    rows.map((row) => row[field]).find((value) => value != null);
  const money = (value: string | number) => (/^\d+(\.\d\d?)?$/.test(String(value)) ? formatMoney(String(value).replace(/\.(\d)$/, ".$10")) : String(value));
  return (
    <section className="panel">
      <h2>{m.import.preview}</h2>
      <div className="scroll" tabIndex={0} role="region" aria-label={m.import.preview}>
        <table className="figures-table close">
          <thead>
            <tr>
              <th scope="col">{m.import.flat}</th>
              <th scope="col">{m.import.owners}</th>
              <th scope="col">{m.import.livesThere}</th>
              <th scope="col" className="figure">
                {m.import.areaShort}
              </th>
              <th scope="col" className="figure">
                {m.import.dues}
              </th>
            </tr>
          </thead>
          <tbody>
            {[...flats].map(([key, rows]) => {
              const tenants = rows.filter((row) => row.part === "tenant");
              const arrears = said(rows, "arrears");
              const interest = said(rows, "arrears_interest");
              const advance = said(rows, "advance");
              const area = said(rows, "area");
              return (
                <tr key={key}>
                  <th scope="row">
                    <strong>{rows[0]!.flat}</strong>
                    <span className="quiet under">{rows[0]!.building}</span>
                  </th>
                  <td>
                    {rows
                      .filter((row) => row.part === "owner")
                      .map((row) => row.name)
                      .join(", ")}
                  </td>
                  <td>
                    {tenants.length > 0
                      ? tenants.map((row) => row.name).join(", ")
                      : rows.some((row) => row.lives_here === true)
                        ? m.import.ownerThere
                        : m.import.nobody}
                  </td>
                  <td className="figure">{area != null && `${area} ${m.measuredIn.sq_ft}`}</td>
                  <td className="figure">
                    {arrears != null && money(arrears)}
                    {interest != null && <span className="quiet under">{`${m.import.withInterest} ${money(interest)}`}</span>}
                    {advance != null && (
                      <>
                        {money(advance)} <span className="quiet">{m.import.inAdvance}</span>
                      </>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

const SHOWN = 100;

/** The server names a row by its place in the request. People know its line in the spreadsheet, and
 * can correct it here without going back to the file. */
function Problems(props: { chosen: Chosen; lines: Line[]; fields: Record<string, string>; look: (next: Chosen) => void }) {
  const { chosen, lines, look } = props;
  const found = Object.entries(props.fields)
    .flatMap(([name, code]) => {
      const [, place, field = ""] = /^rows\.(\d+)\.?(.*)$/.exec(name) ?? [];
      const line = lines[Number(place)];
      return line ? [{ place: Number(place), field, code, line }] : [];
    })
    .sort((a, b) => a.place - b.place);
  const flatOf = (line: Line) => (line.row.flat ?? "").toLowerCase();
  const filled = found.filter(({ code }) => code === "flat_has_records");
  const leaveOut = (flats: string[]) => look({ ...chosen, without: [...new Set([...chosen.without, ...flats])] });
  return (
    <form
      className="panel"
      onSubmit={(event) => {
        event.preventDefault();
        const typed = structuredClone(chosen.typed);
        const values = new FormData(event.currentTarget);
        for (const { line, field } of found) {
          const text = values.get(`${line.id}/${field}`);
          const before = String(line.row[field as keyof Line["row"]] ?? "");
          if (typeof text === "string" && text !== before) (typed[line.id] ??= {})[field] = text;
        }
        look({ ...chosen, typed });
      }}
    >
      <p className="notice bad" role="alert">
        {m.import.wrong(found.length)}
      </p>
      {filled.length > 0 && (
        <p>
          <Button onClick={() => leaveOut(filled.map(({ line }) => flatOf(line)))}>{m.import.leaveOutFilled(filled.length)}</Button>
        </p>
      )}
      <table className="problems-table">
        <thead>
          <tr>
            <th scope="col">{m.import.line}</th>
            <th scope="col">{m.import.who}</th>
            <th scope="col">{m.import.problem}</th>
            <th scope="col">{m.import.correction}</th>
          </tr>
        </thead>
        <tbody>
          {found.slice(0, SHOWN).map(({ field, code, line }) => {
            const what = m.import.column[field as Column] ?? m.import.flat;
            return (
              <tr key={`${line.id}${field}`}>
                <th scope="row" data-label={m.import.line}>
                  {line.number}
                </th>
                <td data-label={m.import.who}>
                  {[line.row.flat, line.row.name].filter(Boolean).join(", ")}
                  <button type="button" className="as-link under" onClick={() => leaveOut([flatOf(line)])}>
                    {m.import.leaveOut}
                  </button>
                </td>
                <td data-label={m.import.problem}>
                  <strong>{what}</strong>
                  <span className="under">{m.fields[code] ?? m.fields.other}</span>
                </td>
                <td data-label={m.import.correction}>
                  <input
                    name={`${line.id}/${field}`}
                    aria-label={m.import.correctionFor(what, line.number)}
                    defaultValue={String(line.row[field as keyof Line["row"]] ?? "")}
                    maxLength={254}
                  />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {found.length > SHOWN && <p className="quiet">{m.opening.andMore(found.length - SHOWN)}</p>}
      <Button type="submit" look="main">
        {m.import.checkAgain}
      </Button>
    </form>
  );
}
