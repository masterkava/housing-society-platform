import { fieldErrors, formatDay } from "@hsp/domain";
import { Button, Failure, Loading } from "@hsp/ui-web";

import { S, saveFile, useChange } from "../../app/api";
import { FormErrors, Text } from "../../app/form";
import { m } from "../../i18n";
import { NotStarted, useYears } from "./shared";
import { useSpan } from "./span";

const PARTS = {
  books: ["journal", "trial-balance", "income-expenditure", "balance-sheet", "receipts-payments", "funds"],
  members: ["bills", "bill-lines", "credit-debit-notes", "receipts", "dues", "gst-charged"],
  vendors: ["vendor-bills", "vendor-payments", "tds", "gst-purchases"],
} as const;
type Key = (typeof PARTS)[keyof typeof PARTS][number];

export function ExportPage() {
  const years = useYears();
  const [span, setSpan] = useSpan();
  const fetching = useChange((file: Key | null) => async (api, path) => {
    const answer = await api.POST(`${S}/book-exports`, {
      params: { path },
      body: { ...span, file },
      parseAs: "arrayBuffer",
    });
    if (answer.data) {
      const days = `${span.start}-to-${span.end}`;
      if (file) saveFile(answer.data as ArrayBuffer, `${file}-${days}.csv`, "text/csv");
      else saveFile(answer.data as ArrayBuffer, `books-${days}.zip`, "application/zip");
    }
    return answer;
  });
  if (years.isPending) return <Loading />;
  if (years.isError) return <Failure error={years.error} />;
  if (years.data.items.length === 0)
    return (
      <>
        <h1>{m.export.title}</h1>
        <NotStarted />
      </>
    );
  const busy = (file: Key | null) => fetching.isPending && fetching.variables === file;
  return (
    <>
      <h1>{m.export.title}</h1>
      <p className="lead">{m.export.lead}</p>
      {fetching.isError && <Failure error={fetching.error} />}
      <section className="panel">
        <h2>{m.export.days}</h2>
        <FormErrors value={fieldErrors(fetching.error)}>
          <div className="range">
            <Text
              name="start"
              label={m.ledger.from}
              type="date"
              value={span.start}
              onChange={(event) => setSpan({ ...span, start: event.target.value })}
            />
            <Text
              name="end"
              label={m.ledger.to}
              type="date"
              value={span.end}
              onChange={(event) => setSpan({ ...span, end: event.target.value })}
            />
            <Button look="main" busy={busy(null)} disabled={!span.start || !span.end} onClick={() => fetching.mutate(null)}>
              {m.export.everything}
            </Button>
          </div>
        </FormErrors>
        <p className="quiet">{m.export.daysHelp}</p>
      </section>
      {(Object.keys(PARTS) as (keyof typeof PARTS)[]).map((part) => (
        <section className="panel" key={part}>
          <h2>{m.export.parts[part]}</h2>
          <ul className="rows">
            {PARTS[part].map((file) => (
              <li key={file}>
                <span>
                  <strong>{m.export.files[file].name}</strong>
                </span>
                <span className="row-actions">
                  <Button
                    aria-label={m.export.one(m.export.files[file].name)}
                    busy={busy(file)}
                    disabled={!span.start || !span.end}
                    onClick={() => fetching.mutate(file)}
                  >
                    {m.export.download}
                  </Button>
                </span>
                <span className="quiet">{m.export.files[file].help}</span>
              </li>
            ))}
          </ul>
        </section>
      ))}
      {span.end && <p className="quiet">{m.export.note(formatDay(span.end))}</p>}
    </>
  );
}
