import type { Schemas } from "@hsp/api-client";
import { formatDay } from "@hsp/domain";
import { Button, Failure, Loading } from "@hsp/ui-web";
import { Link } from "@tanstack/react-router";

import { S, useMySocieties, useRead, useSocietyId } from "../../app/api";
import { m } from "../../i18n";
import { Figure } from "../books/shared";
import { Range, useSpan } from "../books/span";
import { useProfile } from "../queries";

const COLUMNS = ["taxable", "exempt", "central", "state", "integrated", "tax"] as const;

const Figures = ({ of }: { of: Schemas["GstFigures"] }) =>
  COLUMNS.map((column) => <Figure key={column} of={of[column]} blank={column === "integrated"} />);

const Heads = ({ first }: { first: string }) => (
  <thead>
    <tr>
      <th scope="col">{first}</th>
      {COLUMNS.map((column) => (
        <th key={column} scope="col" className="figure">
          {m.gst.columns[column]}
        </th>
      ))}
    </tr>
  </thead>
);

const Total = ({ of }: { of: Schemas["GstFigures"] }) => (
  <tr className="sum last">
    <th scope="row">{m.gst.together}</th>
    <Figures of={of} />
  </tr>
);

export function GstPage() {
  const [span, setSpan] = useSpan();
  const societyId = useSocietyId();
  const details = useProfile().data?.details;
  const name = useMySocieties().data?.items.find((society) => society.society_id === societyId)?.name;
  const query = useRead(["billing", "gst", span], (api, path) =>
    api.GET(`${S}/gst-charged`, { params: { path, query: span } }),
  );
  const found = query.data;
  return (
    <>
      <div className="page-head">
        <h1 className="no-print">{m.gst.title}</h1>
        <Button onClick={() => window.print()}>{m.ledger.print}</Button>
      </div>
      <p className="lead no-print">{m.gst.lead}</p>
      <Range span={span} change={setSpan} />
      {query.isError && <Failure error={query.error} />}
      {query.isPending && <Loading />}
      {found && (
        <article className="statement">
          <header>
            <p>{details?.legal_name ?? name}</p>
            <h2>{m.gst.title}</h2>
            <p>
              {m.reports.between(formatDay(found.start), formatDay(found.end))}
              {details?.gstin && `. ${m.settings.gstin} ${details.gstin}`}
            </p>
          </header>
          {found.documents.length === 0 ? (
            <p>{m.gst.nothing}</p>
          ) : (
            <>
              <h3>{m.gst.byMonth}</h3>
              <div className="scroll">
                <table className="figures-table">
                  <Heads first={m.gst.month} />
                  <tbody>
                    {found.months.map((row) => (
                      <tr key={row.month}>
                        <th scope="row">
                          {m.months[Number(row.month.slice(5, 7)) - 1]} {row.month.slice(0, 4)}
                        </th>
                        <Figures of={row} />
                      </tr>
                    ))}
                    <Total of={found.total} />
                  </tbody>
                </table>
              </div>
              <h3>{m.gst.byDocument}</h3>
              <Documents rows={found.documents} total={found.total} />
            </>
          )}
          <p className="quiet">{m.gst.confirm}</p>
        </article>
      )}
    </>
  );
}

function Documents({ rows, total }: { rows: Schemas["GstDocumentView"][]; total: Schemas["GstFigures"] }) {
  const societyId = useSocietyId();
  return (
    <div className="scroll">
      <table className="figures-table">
        <Heads first={m.gst.document} />
        <tbody>
          {rows.map((row) => (
            <tr key={row.document_id}>
              <th scope="row">
                {row.kind === "invoice" ? (
                  <Link to="/s/$societyId/bills/$invoiceId" params={{ societyId, invoiceId: row.document_id }}>
                    {row.number}
                  </Link>
                ) : (
                  <Link to="/s/$societyId/notes/$noteId" params={{ societyId, noteId: row.document_id }}>
                    {row.number}
                  </Link>
                )}
                <span className="quiet under">
                  {[formatDay(row.on), row.kind !== "invoice" && m.gst.kinds[row.kind], row.flat, row.party_name]
                    .filter(Boolean)
                    .join(", ")}
                </span>
              </th>
              <Figures of={row} />
            </tr>
          ))}
          <Total of={total} />
        </tbody>
      </table>
    </div>
  );
}
