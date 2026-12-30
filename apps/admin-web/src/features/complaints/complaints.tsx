import type { Schemas } from "@hsp/api-client";
import { complaintState, complaintStep, formatInstant, whoWorks } from "@hsp/domain";
import { Badge, Button, Failure, Loading } from "@hsp/ui-web";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { useDeferredValue, useState } from "react";

import { S, useComplaintPhotos, useMay, usePages, useRead, useSocietyId } from "../../app/api";
import { m } from "../../i18n";
import { type Act, StepDialog } from "./steps";
import { NewComplaintDialog } from "./new";
import { PhotoRow } from "./photos";
import { WriteForm } from "./write";

type Row = Schemas["ComplaintSummary"];
type View = keyof typeof m.complaints.views;

const VIEWS = Object.keys(m.complaints.views) as View[];

/** The view is part of the address, so that Back returns to it. */
export const complaintSearch = (search: Record<string, unknown>): { view?: View } => {
  const view = VIEWS.find((one) => one === search.view);
  return view ? { view } : {};
};

const QUERY = {
  active: {},
  waiting: { waiting: true },
  late: { late: true },
  mine: { mine: true },
  resolved: { show: "resolved" },
  closed: { show: "closed" },
} as const;

export function ComplaintsPage() {
  const societyId = useSocietyId();
  const { view = "active" } = useSearch({ from: "/s/$societyId/complaints" });
  // For somebody of one building only, the office writes things down.
  const mayAdd = useMay("complaints.complaint.manage");
  const seesRules = useMay("complaints.complaint.read");
  const [text, setText] = useState("");
  const [kind, setKind] = useState<Row["category"] | "">("");
  const [adding, setAdding] = useState(false);
  const navigate = useNavigate();
  const q = useDeferredValue(text.trim());
  const counts = useRead(["complaints", "counts"], (api, path) =>
    api.GET(`${S}/complaint-counts`, { params: { path } }),
  ).data;
  const list = usePages(["complaints", "list", { view, q, kind }], (cursor) => (api, path) =>
    api.GET(`${S}/complaints`, {
      params: {
        path,
        query: {
          ...QUERY[view],
          ...(q ? { q } : {}),
          ...(kind ? { category: kind } : {}),
          ...(cursor ? { cursor } : {}),
        },
      },
    }),
  );
  const count: Partial<Record<View, number | undefined>> = {
    active: counts?.active,
    waiting: counts?.waiting,
    late: counts?.late,
    mine: counts?.mine,
    resolved: counts?.to_confirm,
  };
  return (
    <>
      <div className="page-head">
        <h1>{m.complaints.title}</h1>
        <div className="row-actions">
          {seesRules && (
            <Link to="/s/$societyId/complaints/rules" params={{ societyId }}>
              {m.complaints.rules}
            </Link>
          )}
          {mayAdd && (
            <Button look="main" onClick={() => setAdding(true)}>
              {m.complaints.add}
            </Button>
          )}
        </div>
      </div>
      <nav aria-label={m.complaints.viewsLabel}>
        <ul className="views">
          {VIEWS.map((one) => (
            <li key={one}>
              <Link
                to="/s/$societyId/complaints"
                params={{ societyId }}
                search={one === "active" ? {} : { view: one }}
                aria-current={one === view ? "page" : undefined}
                activeProps={{}}
              >
                {m.complaints.views[one]}
                {count[one] !== undefined && (
                  <span className={one === "late" && count[one] ? "bad" : ""}>{count[one]}</span>
                )}
              </Link>
            </li>
          ))}
        </ul>
      </nav>
      <div className="document-filter">
        <input
          type="search"
          aria-label={m.complaints.search}
          placeholder={m.complaints.search}
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
        <select
          aria-label={m.complaints.kind}
          value={kind}
          onChange={(event) => setKind(event.target.value as Row["category"] | "")}
        >
          <option value="">{m.complaints.everyKind}</option>
          {Object.entries(m.complaintCategory).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </div>
      {list.isPending && <Loading />}
      {list.isError && <Failure error={list.error} retry={() => void list.refetch()} />}
      {list.rows?.length === 0 && (
        <div className="empty">
          <h2>{m.complaints.empty}</h2>
          <p>{q || kind ? m.complaints.nothingHelp : m.complaints.emptyHelp}</p>
        </div>
      )}
      <ul className="choices complaint-rows">
        {list.rows?.map((row) => (
          <li key={row.id}>
            <Link to="/s/$societyId/complaints/$complaintId" params={{ societyId, complaintId: row.id }}>
              <span>
                <strong className={row.unread ? "unread" : ""}>{row.title}</strong>
                {row.unread && <span className="sr-only"> ({m.complaints.unread})</span>}
                <br />
                <span className="quiet">
                  {[row.reference, m.complaintCategory[row.category], whereOf(row)].join(" · ")}
                  <br />
                  {[whoWorks(row) || m.complaints.nobody, dueText(row)]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
              </span>
              <span className="badges">
                <Marks row={row} />
              </span>
            </Link>
          </li>
        ))}
      </ul>
      {list.hasNextPage && (
        <Button busy={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
      {adding && (
        <NewComplaintDialog
          close={() => setAdding(false)}
          done={(saved) =>
            void navigate({
              to: "/s/$societyId/complaints/$complaintId",
              params: { societyId, complaintId: saved.id },
            })
          }
        />
      )}
    </>
  );
}

const active = (row: Row) => row.status !== "resolved" && row.status !== "closed";
const dueText = (row: Row) =>
  active(row) && (row.late ? m.complaints.wasDue : m.complaints.due)(formatInstant(row.due_at));

/** The flat, or the building, and the exact place in it. */
export const whereOf = (row: Row) =>
  [
    row.place === "home" ? row.unit_label : row.place === "building" ? row.building : m.complaintPlace.society,
    row.location,
  ]
    .filter(Boolean)
    .join(", ");

function Marks({ row }: { row: Row }) {
  const { tone, text } = complaintState(row);
  return (
    <>
      {row.late && <Badge tone="bad">{m.complaintLate}</Badge>}
      {row.priority === "urgent" && active(row) && <Badge tone="warn">{m.complaintPriority.urgent}</Badge>}
      <Badge tone={tone}>{text}</Badge>
    </>
  );
}

/** What the office does most, in this order. The first one stands out. */
const STEPS: Act[] = ["assign", "start", "resolve", "hold", "change", "reopen", "close"];

export function ComplaintPage({ complaintId }: { complaintId: string }) {
  const societyId = useSocietyId();
  const [step, setStep] = useState<Act | null>(null);
  const query = useRead(["complaints", complaintId], (api, path) =>
    api.GET(`${S}/complaints/{complaint_id}`, { params: { path: { ...path, complaint_id: complaintId } } }),
  );
  const count = query.data?.timeline.reduce((sum, entry) => sum + entry.photos.length, 0) ?? 0;
  const urls = useComplaintPhotos(complaintId, count);
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const row = query.data;
  const steps = STEPS.filter((one) => row.may.includes(one));
  // Somebody has it already, so the next thing is the work itself.
  const main = row.assignee_id ? steps.find((one) => one !== "assign") : steps[0];
  return (
    <>
      <Link to="/s/$societyId/complaints" params={{ societyId }} className="back">
        {m.complaints.title}
      </Link>
      <div className="page-head">
        <div>
          <h1>{row.title}</h1>
          <p className="quiet">{[row.reference, m.complaintCategory[row.category], whereOf(row)].join(" · ")}</p>
        </div>
        <span className="row-actions">
          <Marks row={row} />
        </span>
      </div>
      {steps.length > 0 && (
        <section className="panel next">
          <h2>{m.complaints.next}</h2>
          <p>{m.complaints.lead[row.status]}</p>
          {row.escalated_at && active(row) && <p>{m.complaints.escalated(formatInstant(row.escalated_at))}</p>}
          <div className="actions">
            {steps.map((one) => (
              <Button key={one} look={one === main && one !== "close" ? "main" : "plain"} onClick={() => setStep(one)}>
                {one === "assign" && row.assignee_id ? m.complaints.steps.assignAgain : m.complaints.steps[one as "assign"]}
              </Button>
            ))}
          </div>
        </section>
      )}
      <div className="columns">
        <section className="panel">
          <h2>{m.complaints.history}</h2>
          <ol className="timeline">
            {row.timeline.map((entry) => (
              <li key={entry.id}>
                <div className={entry.internal ? "inside" : ""}>
                  <strong>{complaintStep(entry)}</strong>
                  <br />
                  <span className="quiet">{m.complaints.by(entry.by, formatInstant(entry.at))}</span>
                  {entry.kind === "raised" && row.details && <p>{row.details}</p>}
                  {entry.note && <p>{entry.note}</p>}
                  <PhotoRow photos={entry.photos} urls={urls} />
                </div>
              </li>
            ))}
          </ol>
          <WriteForm row={row} />
        </section>
        <section className="panel">
          <h2>{m.complaints.about}</h2>
          <dl className="facts">
            <dt>{m.complaints.raisedBy}</dt>
            <dd>{row.by_office ? m.complaints.byOffice(row.raised_by) : row.raised_by}</dd>
            {row.unit_id && (
              <>
                <dt>{m.complaints.flat}</dt>
                <dd>
                  <Link to="/s/$societyId/flats/$unitId" params={{ societyId, unitId: row.unit_id }}>
                    {row.unit_label}
                  </Link>
                </dd>
              </>
            )}
            <dt>{m.complaints.worker}</dt>
            <dd>{whoWorks(row) || m.complaints.nobody}</dd>
            <dt>{m.complaints.urgency}</dt>
            <dd>{m.complaintPriority[row.priority]}</dd>
            {active(row) && (
              <>
                <dt>{m.complaints.dueLabel}</dt>
                <dd>{formatInstant(row.due_at)}</dd>
              </>
            )}
            {row.rating !== null && (
              <>
                <dt>{m.complaints.rating}</dt>
                <dd>{m.rating(row.rating)}</dd>
              </>
            )}
          </dl>
          {row.shared_with_owner && <p className="quiet">{m.complaints.owner}</p>}
        </section>
      </div>
      {step && <StepDialog step={step} row={row} close={() => setStep(null)} />}
    </>
  );
}
