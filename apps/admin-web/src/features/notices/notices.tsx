import type { Schemas } from "@hsp/api-client";
import { fieldErrors, formatDay, formatInstant, today } from "@hsp/domain";
import { Badge, Button, Failure, Field, Loading } from "@hsp/ui-web";
import { Link, useNavigate } from "@tanstack/react-router";
import { type ComponentProps, useEffect, useState } from "react";

import { S, useChange, useMay, usePages, useRead, useSocietyId } from "../../app/api";
import { FormDialog, FormErrors, Pick, ReasonDialog, required, Text, useFormErrors } from "../../app/form";
import { m } from "../../i18n";
import { asInput, type Audience, AudienceFields, audienceOf, everyone, unfinished, useAudienceName } from "./audience";
import { Body } from "./body";
import { EmergencyDialog } from "./emergency";
import { MeetingFields, MeetingState, type MeetingChoice, tooLateOn } from "./meeting";

type Notice = Schemas["NoticeView"];
type Kind = Schemas["NoticeKind"];
type Show = keyof typeof m.notices.show;

export const noticeSearch = (search: Record<string, unknown>): { show?: Show } =>
  search.show === "open" ? { show: "open" } : {};

const TONES: Record<Notice["status"], ComponentProps<typeof Badge>["tone"]> = {
  draft: "plain",
  submitted: "warn",
  scheduled: "blue",
  sent: "good",
  failed: "bad",
  withdrawn: "plain",
  discarded: "plain",
};

const useNotices = (show: Show) =>
  usePages(["notices", show], (cursor) => (api, path) =>
    api.GET(`${S}/notices`, { params: { path, query: { show, ...(cursor ? { cursor } : {}) } } }),
  );

export function NoticesPage({ show = "sent" }: { show?: Show | undefined }) {
  const societyId = useSocietyId();
  const navigate = useNavigate();
  const mayWrite = useMay("announcements.notice.manage");
  const mayPublish = useMay("announcements.notice.publish");
  const maySendEmergency = useMay("announcements.emergency.send");
  const [emergency, setEmergency] = useState(false);
  const list = useNotices(show);
  const open = useNotices("open");
  const waiting = open.rows?.filter((row) => row.status === "submitted").length ?? 0;
  const params = { societyId };
  return (
    <>
      <div className="page-head">
        <h1>{m.notices.title}</h1>
        <div className="actions">
          {mayWrite && (
            <Link className="button main" to="/s/$societyId/notices/new" params={params}>
              {m.notices.write}
            </Link>
          )}
          {maySendEmergency && (
            <Button look="danger" onClick={() => setEmergency(true)}>
              {m.notices.emergency}
            </Button>
          )}
        </div>
      </div>
      <nav className="tabs" aria-label={m.notices.title}>
        {(Object.keys(m.notices.show) as Show[]).map((one) => (
          <Link
            key={one}
            to="/s/$societyId/notices"
            params={params}
            search={one === "sent" ? {} : { show: one }}
            className="tab"
            aria-current={one === show ? "page" : undefined}
          >
            {m.notices.show[one]}
            {one === "open" && mayPublish && waiting > 0 && <span className="count">{waiting}</span>}
          </Link>
        ))}
      </nav>
      {list.isPending && <Loading />}
      {list.isError && <Failure error={list.error} retry={() => void list.refetch()} />}
      {list.rows?.length === 0 && (
        <div className="empty">
          <h2>{show === "sent" ? m.notices.empty : m.notices.noneOpen}</h2>
          <p>{show === "sent" ? m.notices.emptyHelp : m.notices.noneOpenHelp}</p>
        </div>
      )}
      {list.rows && list.rows.length > 0 && <NoticeList rows={list.rows} />}
      {list.hasNextPage && (
        <Button busy={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
      {emergency && (
        <EmergencyDialog
          close={() => setEmergency(false)}
          done={({ id }) => void navigate({ to: "/s/$societyId/notices/$noticeId", params: { ...params, noticeId: id } })}
        />
      )}
    </>
  );
}

function NoticeList({ rows }: { rows: Notice[] }) {
  const societyId = useSocietyId();
  const audienceName = useAudienceName();
  return (
    <ul className="board">
      {rows.map((row) => (
        <li key={row.id} className={row.status === "withdrawn" ? "past" : row.kind}>
          <Link to="/s/$societyId/notices/$noticeId" params={{ societyId, noticeId: row.id }}>
            <span className="quiet">{m.noticeKind[row.kind]}</span>
            <strong>{row.title}</strong>
            <span className="quiet">
              {audienceName(row)}. {moment(row)}
            </span>
          </Link>
          <span className="board-end">
            {row.status === "sent" ? (
              <Read reach={row.reach} />
            ) : (
              <Badge tone={TONES[row.status]}>{m.notices.status[row.status]}</Badge>
            )}
          </span>
        </li>
      ))}
    </ul>
  );
}

const moment = (row: Notice) =>
  row.sent_at
    ? m.notices.sentAt(formatInstant(row.sent_at))
    : row.status === "scheduled" && row.send_at
      ? m.notices.goesOut(formatInstant(row.send_at))
      : m.notices.writtenBy(row.written_by ?? "", formatInstant(row.updated_at));

function Read({ reach }: { reach: Notice["reach"] }) {
  return (
    <span className="read">
      {m.notices.readBy(reach.read, reach.told)}
      <progress value={reach.read} max={Math.max(reach.told, 1)} aria-hidden="true" />
    </span>
  );
}

// Writing

export function EditNoticePage({ noticeId }: { noticeId?: string }) {
  const mayWrite = useMay("announcements.notice.manage");
  const query = useNotice(noticeId ?? "", noticeId !== undefined);
  if (!mayWrite) return <p className="lead">{m.errors["access.denied"]}</p>;
  if (!noticeId) return <NoticeForm notice={null} />;
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  return <NoticeForm notice={query.data} />;
}

const useNotice = (notice_id: string, enabled = true) =>
  useRead(
    ["notices", "one", notice_id],
    (api, path) => api.GET(`${S}/notices/{notice_id}`, { params: { path: { ...path, notice_id } } }),
    enabled,
  );

function NoticeForm({ notice }: { notice: Notice | null }) {
  const societyId = useSocietyId();
  const navigate = useNavigate();
  const [kind, setKind] = useState<Kind>(notice?.kind ?? "general");
  const [title, setTitle] = useState(notice?.title ?? "");
  const [body, setBody] = useState(notice?.body ?? "");
  const [audience, setAudience] = useState<Audience>(notice ? audienceOf(notice) : everyone);
  const [meeting, setMeeting] = useState<MeetingChoice>({ kind: notice?.meeting?.kind ?? "annual", on: notice?.meeting?.on ?? "" });
  // Fixed when the form opens, so that a change by somebody else in the meantime is noticed.
  const [version] = useState(notice?.version ?? 1);
  const { emergency: _, ...kinds } = m.noticeKind;
  const leave = (noticeId: string) =>
    void navigate({ to: "/s/$societyId/notices/$noticeId", params: { societyId, noticeId } });
  const save = useChange<Notice, FormData>(
    (values) => (api, path) => {
      const input = {
        kind,
        title: required(values, "title"),
        body: required(values, "body"),
        audience: asInput(audience),
        show_until: required(values, "show_until"),
        urgent: kind === "service" && values.has("urgent"),
        meeting: kind === "meeting" ? meeting : null,
      };
      return notice
        ? api.PUT(`${S}/notices/{notice_id}`, {
            params: { path: { ...path, notice_id: notice.id } },
            body: { ...input, version },
          })
        : api.POST(`${S}/notices`, { params: { path }, body: input });
    },
    (saved) => leave(saved.id),
  );
  return (
    <>
      <h1>{notice ? m.notices.change : m.notices.write}</h1>
      <div className="writing">
        <form
          className="panel"
          onSubmit={(event) => {
            event.preventDefault();
            save.mutate(new FormData(event.currentTarget));
          }}
        >
          {save.isError && <Failure error={save.error} />}
          <FormErrors value={fieldErrors(save.error)}>
            <Pick
              name="kind"
              label={m.notices.kind}
              options={kinds}
              value={kind}
              onChange={(event) => setKind(event.target.value as Kind)}
            />
            {kind === "meeting" && <MeetingFields value={meeting} change={setMeeting} />}
            <Text
              name="title"
              label={m.notices.heading}
              required
              minLength={3}
              maxLength={120}
              value={title}
              onChange={(event) => setTitle(event.target.value)}
            />
            <Body
              label={m.notices.body}
              help={m.notices.bodyHelp}
              rows={7}
              value={body}
              onChange={(event) => setBody(event.target.value)}
            />
            <AudienceFields value={audience} change={setAudience} />
            <Text
              name="show_until"
              label={m.notices.until}
              help={m.notices.untilHelp}
              type="date"
              required
              min={today()}
              defaultValue={notice?.show_until ?? today(new Date(Date.now() + 30 * 86_400_000))}
            />
            {kind === "service" && (
              <>
                <label className="tick">
                  <input type="checkbox" name="urgent" defaultChecked={notice?.urgent ?? false} />
                  {m.notices.urgent}
                </label>
                <p className="quiet">{m.notices.urgentHelp}</p>
              </>
            )}
          </FormErrors>
          <div className="actions">
            <Button type="submit" look="main" busy={save.isPending} disabled={unfinished(audience)}>
              {m.notices.saveDraft}
            </Button>
            <Button
              onClick={() =>
                notice ? leave(notice.id) : void navigate({ to: "/s/$societyId/notices", params: { societyId } })
              }
            >
              {m.common.cancel}
            </Button>
          </div>
        </form>
        <section className="preview-side" aria-label={m.notices.preview}>
          <h2>{m.notices.preview}</h2>
          <Sheet kind={kind} title={title || m.notices.previewTitle} body={body || m.notices.previewBody} />
        </section>
      </div>
    </>
  );
}

/** The notice as it hangs on the board. */
function Sheet({ kind, title, body }: { kind: Kind; title: string; body: string }) {
  return (
    <article className={`sheet ${kind}`}>
      <p className="sheet-kind">{m.noticeKind[kind]}</p>
      <h2>{title}</h2>
      <p className="sheet-body">{body}</p>
    </article>
  );
}

// One notice

type Step = "publish" | "return" | "withdraw" | "discard";

export function NoticePage({ noticeId }: { noticeId: string }) {
  const societyId = useSocietyId();
  const audienceName = useAudienceName();
  const query = useNotice(noticeId);
  const notice = query.data;
  const { refetch } = query;
  const goingOut =
    notice?.status === "scheduled" && notice.send_at !== null && Date.parse(notice.send_at) <= Date.now() + 5_000;
  const moving = goingOut || (notice?.status === "sent" && notice.reach.alerts_waiting > 0);
  useEffect(() => {
    if (!moving) return;
    const timer = setInterval(() => void refetch(), 3_000);
    return () => clearInterval(timer);
  }, [moving, refetch]);
  if (query.isPending) return <Loading />;
  if (!notice) return <Failure error={query.error!} retry={() => void query.refetch()} />;
  return (
    <>
      <p className="back">
        <Link
          to="/s/$societyId/notices"
          params={{ societyId }}
          search={["sent", "withdrawn"].includes(notice.status) ? {} : { show: "open" }}
        >
          {m.notices.title}
        </Link>
      </p>
      <div className="page-head">
        <h1>{notice.title}</h1>
        <Badge tone={TONES[notice.status]}>{m.notices.status[notice.status]}</Badge>
      </div>
      <State notice={notice} goingOut={goingOut} />
      <MeetingState notice={notice} />
      <Actions notice={notice} />
      <div className="writing">
        <div>
          <Sheet kind={notice.kind} title={notice.title} body={notice.body} />
        </div>
        <section className="panel">
          <dl className="facts">
            <dt>{m.notices.who}</dt>
            <dd>{audienceName(notice)}</dd>
            {notice.meeting && (
              <>
                <dt>{m.noticeKind.meeting}</dt>
                <dd>{m.notices.meetingFact(m.notices.meetingKind[notice.meeting.kind], formatDay(notice.meeting.on))}</dd>
              </>
            )}
            <dt>{m.notices.until}</dt>
            <dd>{formatDay(notice.show_until)}</dd>
          </dl>
          <p className="quiet spaced">
            {notice.written_by && `${m.notices.writtenBy(notice.written_by, formatInstant(notice.updated_at))}. `}
            {notice.published_by && `${m.notices.publishedBy(notice.published_by)}. `}
            {notice.sent_at && `${m.notices.sentAt(formatInstant(notice.sent_at))}.`}
          </p>
        </section>
      </div>
      {notice.sent_at && <Reached notice={notice} />}
    </>
  );
}

function State({ notice, goingOut }: { notice: Notice; goingOut: boolean }) {
  if (notice.status === "draft" && notice.reject_reason)
    return <p className="notice warn">{m.notices.returned(notice.reject_reason)}</p>;
  if (notice.status === "submitted") return <p className="notice warn">{m.notices.submitted}</p>;
  if (notice.status === "failed") return <p className="notice bad">{m.notices.failed}</p>;
  if (notice.status === "scheduled")
    return (
      <p className="notice good" role="status">
        {goingOut ? m.notices.goingOut : m.notices.goesOut(formatInstant(notice.send_at!))}
      </p>
    );
  if (notice.status === "withdrawn")
    return (
      <p className="notice warn">
        {m.notices.withdrawn(formatInstant(notice.withdrawn_at!), notice.withdraw_reason ?? "")}
      </p>
    );
  return null;
}

function Actions({ notice }: { notice: Notice }) {
  const societyId = useSocietyId();
  const navigate = useNavigate();
  const mayWrite = useMay("announcements.notice.manage");
  const mayPublish = useMay("announcements.notice.publish");
  const mayWithdraw = useMay("announcements.notice.withdraw");
  const [step, setStep] = useState<Step | null>(null);
  const path_ = { notice_id: notice.id };
  const submit = useChange(() => (api, path) =>
    api.POST(`${S}/notices/{notice_id}/submit`, { params: { path: { ...path, ...path_ } } }),
  );
  const { status } = notice;
  const editable = status === "draft" || status === "failed";
  const open = editable || status === "submitted";
  const close = () => setStep(null);
  return (
    <>
      {submit.isError && <Failure error={submit.error} />}
      <div className="actions above">
        {mayPublish && open && (
          <Button look="main" onClick={() => setStep("publish")}>
            {m.notices.publish}
          </Button>
        )}
        {mayWrite && !mayPublish && status === "draft" && (
          <Button look="main" busy={submit.isPending} onClick={() => submit.mutate()}>
            {m.notices.submit}
          </Button>
        )}
        {mayWrite && editable && (
          <Link
            className="button plain"
            to="/s/$societyId/notices/$noticeId/edit"
            params={{ societyId, noticeId: notice.id }}
          >
            {m.common.change}
          </Link>
        )}
        {mayPublish && status === "submitted" && (
          <Button onClick={() => setStep("return")}>{m.notices.return}</Button>
        )}
        {mayWrite && open && <Button onClick={() => setStep("discard")}>{m.notices.discard}</Button>}
        {mayWithdraw && (status === "sent" || status === "scheduled") && (
          <Button look="danger" onClick={() => setStep("withdraw")}>
            {m.notices.withdraw}
          </Button>
        )}
      </div>
      {step === "publish" && <PublishDialog notice={notice} close={close} />}
      {step === "return" && (
        <ReasonDialog
          title={m.notices.returnTitle}
          submit={m.notices.return}
          close={close}
          send={(reason) => (api, path) =>
            api.POST(`${S}/notices/{notice_id}/return`, { params: { path: { ...path, ...path_ } }, body: { reason } })
          }
        />
      )}
      {step === "withdraw" && (
        <ReasonDialog
          title={m.notices.withdrawTitle}
          help={m.notices.withdrawHelp}
          submit={m.notices.withdraw}
          look="danger"
          close={close}
          send={(reason) => (api, path) =>
            api.POST(`${S}/notices/{notice_id}/withdraw`, { params: { path: { ...path, ...path_ } }, body: { reason } })
          }
        />
      )}
      {step === "discard" && (
        <FormDialog
          title={m.notices.discardTitle}
          submit={m.notices.discard}
          look="danger"
          close={close}
          send={() => (api, path) =>
            api.POST(`${S}/notices/{notice_id}/discard`, { params: { path: { ...path, ...path_ } } })
          }
          done={() => void navigate({ to: "/s/$societyId/notices", params: { societyId }, search: { show: "open" } })}
        >
          <p>{m.notices.discardHelp}</p>
        </FormDialog>
      )}
    </>
  );
}

function PublishDialog({ notice, close }: { notice: Notice; close: () => void }) {
  const [later, setLater] = useState(false);
  const [version] = useState(notice.version);
  const [at, setAt] = useState("");
  const { meeting } = notice;
  // Without a time it is still open whether it will be late.
  const day = later ? at.slice(0, 10) : today();
  const late = tooLateOn(meeting, day);
  return (
    <FormDialog
      title={m.notices.publishTitle}
      submit={m.notices.publish}
      close={close}
      send={(values) => (api, path) =>
        api.POST(`${S}/notices/{notice_id}/publish`, {
          params: { path: { ...path, notice_id: notice.id } },
          // The field has no zone of its own. The society is in India wherever this browser is.
          body: {
            version,
            send_at: later ? `${required(values, "send_at")}:00+05:30` : null,
            accept_short_notice: values.has("all_the_same"),
          },
        })
      }
    >
      <fieldset className="stack-set">
        <legend>{m.notices.when}</legend>
        <div className="wheres">
          {[false, true].map((one) => (
            <label key={String(one)} className="tick">
              <input type="radio" name="later" checked={later === one} onChange={() => setLater(one)} />
              {one ? m.notices.later : m.notices.now}
            </label>
          ))}
        </div>
      </fieldset>
      <SendAt later={later} change={setAt} />
      {meeting?.send_by && (
        <p className={late ? "notice warn" : "quiet"} role="status">
          {(late ? m.notices.tooLateThen : m.notices.inTime)(m.notices.clearDays(meeting.days_needed ?? 0), formatDay(meeting.send_by))}
        </p>
      )}
      {late && (
        <label className="tick">
          <input type="checkbox" name="all_the_same" required />
          {m.notices.allTheSame}
        </label>
      )}
      {meeting?.send_by && <p className="quiet">{m.notices.onPaper}</p>}
      <p className="quiet">{m.notices.publishHelp}</p>
    </FormDialog>
  );
}

function SendAt({ later, change }: { later: boolean; change: (at: string) => void }) {
  const errors = useFormErrors();
  if (!later) return null;
  return (
    <Field label={m.notices.at} error={errors.send_at}>
      {(field) => <input {...field} name="send_at" type="datetime-local" required min={`${today()}T00:00`} onChange={(event) => change(event.target.value)} />}
    </Field>
  );
}

// Its reach

function Reached({ notice }: { notice: Notice }) {
  const { reach } = notice;
  const figures: [string, number][] = [
    [m.notices.told, reach.told],
    [m.notices.read, reach.read],
    [m.notices.rang, reach.alerts_sent],
    ...(reach.alerts_waiting ? [[m.notices.waiting, reach.alerts_waiting] as [string, number]] : []),
    ...(reach.alerts_failed ? [[m.notices.notRung, reach.alerts_failed] as [string, number]] : []),
    [m.notices.withoutApp, reach.without_app],
  ];
  return (
    <section className="panel">
      <h2>{m.notices.reach}</h2>
      <dl className="counts">
        {figures.map(([name, count]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>{count}</dd>
          </div>
        ))}
      </dl>
      <Recipients notice_id={notice.id} />
    </section>
  );
}

type Which = keyof typeof m.notices.which;

function Recipients({ notice_id }: { notice_id: string }) {
  const [show, setShow] = useState<Which>("all");
  const list = usePages(["notices", "recipients", notice_id, show], (cursor) => (api, path) =>
    api.GET(`${S}/notices/{notice_id}/recipients`, {
      params: { path: { ...path, notice_id }, query: { show, ...(cursor ? { cursor } : {}) } },
    }),
  );
  return (
    <>
      <div className="page-head spaced">
        <h3>{m.notices.recipients}</h3>
        <select
          className="switcher"
          aria-label={m.notices.recipients}
          value={show}
          onChange={(event) => setShow(event.target.value as Which)}
        >
          {Object.entries(m.notices.which).map(([value, text]) => (
            <option key={value} value={value}>
              {text}
            </option>
          ))}
        </select>
      </div>
      {list.isPending && <Loading />}
      {list.isError && <Failure error={list.error} retry={() => void list.refetch()} />}
      {list.rows?.length === 0 && <p className="quiet">{m.notices.noneHere}</p>}
      {list.rows && list.rows.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>{m.notices.name}</th>
              <th>{m.notices.flats}</th>
              <th>{m.notices.seen}</th>
              <th>{m.notices.phone}</th>
            </tr>
          </thead>
          <tbody>
            {list.rows.map((row) => (
              <tr key={row.id}>
                <th scope="row">{row.name}</th>
                <td data-label={m.notices.flats}>{row.flats ?? ""}</td>
                <td data-label={m.notices.seen}>
                  {!row.has_login ? (
                    <Badge tone="warn">{m.notices.tell}</Badge>
                  ) : row.read_at ? (
                    formatInstant(row.read_at)
                  ) : (
                    <span className="quiet">{m.notices.unread}</span>
                  )}
                </td>
                <td data-label={m.notices.phone}>
                  {row.has_login && (row.alert ? (m.notices.alert[row.alert] ?? row.alert) : m.notices.silent)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {list.hasNextPage && (
        <Button busy={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
    </>
  );
}
