import { fieldErrors, formatInstant, result, STATES } from "@hsp/domain";
import { Button, Dialog, Failure, Field, focusFirstError, Loading } from "@hsp/ui-web";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { type FormEvent, useRef, useState } from "react";

import { type Society, useApi, useMay } from "../app/api";
import { StatusBadge } from "../components/status-badge";
import { m } from "../i18n";
import { ActivityList } from "./activity";

export function SocietyPage({ societyId }: { societyId: string }) {
  const api = useApi();
  const maySeeActivity = useMay("platform.audit.read");
  const query = useQuery({
    queryKey: ["society", societyId],
    queryFn: () =>
      result(
        api.GET("/platform/v1/societies/{society_id}", {
          params: { path: { society_id: societyId } },
        }),
      ),
  });
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const society = query.data;
  return (
    <>
      <Link to="/" className="back">
        {m.common.back}
      </Link>
      <div className="page-head">
        <h1>{society.name}</h1>
        <StatusBadge status={society.status} />
      </div>
      <div className="columns">
        <div>
          <StatusPanel society={society} />
          <AdministratorPanel society={society} />
        </div>
        <div>
          <dl className="panel facts">
            <dt>{m.societies.type}</dt>
            <dd>{m.type[society.organisation_type]}</dd>
            <dt>{m.societies.state}</dt>
            <dd>{STATES[society.state_code] ?? society.state_code}</dd>
            <dt>{m.societies.created}</dt>
            <dd>{formatInstant(society.created_at)}</dd>
            <dt>{m.societies.activated}</dt>
            <dd>{society.activated_at ? formatInstant(society.activated_at) : m.societies.notActivated}</dd>
          </dl>
          {maySeeActivity && (
            <section className="panel">
              <h2>{m.activity.history}</h2>
              <ActivityList societyId={society.society_id} />
            </section>
          )}
        </div>
      </div>
    </>
  );
}

/** Shows the server's answer at once, and refreshes what else depends on it. */
function useSaved() {
  const queries = useQueryClient();
  return (society: Society) => {
    queries.setQueryData(["society", society.society_id], society);
    void queries.invalidateQueries({ queryKey: ["societies"] });
    void queries.invalidateQueries({ queryKey: ["activity"] });
  };
}

type Change = "activate" | "resume" | "suspend";

function StatusPanel({ society }: { society: Society }) {
  const mayManage = useMay("platform.society.manage");
  const [change, setChange] = useState<Change | null>(null);
  const next = { onboarding: "activate", active: "suspend", suspended: "resume", closed: null } as const;
  const offered = next[society.status];
  return (
    <section className="panel">
      <h2>{m.status[society.status]}</h2>
      <p>{m.statusHelp[society.status]}</p>
      {mayManage && offered && (
        <Button look={offered === "suspend" ? "danger" : "main"} onClick={() => setChange(offered)}>
          {m.change[offered]}
        </Button>
      )}
      {change && <ChangeDialog society={society} change={change} close={() => setChange(null)} />}
    </section>
  );
}

function ChangeDialog(props: { society: Society; change: Change; close: () => void }) {
  const { society, change, close } = props;
  const api = useApi();
  const saved = useSaved();
  const queries = useQueryClient();
  const save = useMutation({
    mutationFn: (reason: string) => {
      const request = { params: { path: { society_id: society.society_id } }, body: { reason } };
      return result(
        change === "suspend"
          ? api.POST("/platform/v1/societies/{society_id}/suspend", request)
          : api.POST("/platform/v1/societies/{society_id}/activate", request),
      );
    },
    onSuccess: (updated) => {
      saved(updated);
      close();
    },
    // Somebody else may have changed it. Show how it is now, behind the message.
    onError: () => void queries.invalidateQueries({ queryKey: ["society", society.society_id] }),
  });
  const errors = fieldErrors(save.error);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    save.mutate(String(new FormData(event.currentTarget).get("reason")));
  }

  return (
    <Dialog title={m.change.title[change]} close={close}>
      <p>
        <strong>{society.name}</strong>
      </p>
      <p>{m.statusHelp[change === "suspend" ? "suspended" : "active"]}</p>
      {change === "activate" && !society.administrator_name && (
        <p className="notice warn">{m.change.noAdministrator}</p>
      )}
      {save.isError && <Failure error={save.error} />}
      <form onSubmit={submit}>
        <Field label={m.change.reason} help={m.change.reasonHelp} error={errors.reason}>
          {(field) => <textarea {...field} name="reason" required minLength={3} maxLength={200} rows={3} autoFocus />}
        </Field>
        <div className="actions">
          <Button type="submit" look={change === "suspend" ? "danger" : "main"} busy={save.isPending}>
            {m.change[change]}
          </Button>
          <Button onClick={close}>{m.common.cancel}</Button>
        </div>
      </form>
    </Dialog>
  );
}

function AdministratorPanel({ society }: { society: Society }) {
  const mayInvite = useMay("platform.society.create") && society.status !== "closed";
  const [open, setOpen] = useState(false);
  return (
    <section className="panel">
      <h2>{m.administrator.title}</h2>
      <p>
        {society.administrator_name
          ? m.administrator.invited(society.administrator_name)
          : m.administrator.nobody}
      </p>
      {open ? (
        <InviteForm society={society} close={() => setOpen(false)} />
      ) : (
        mayInvite && (
          <Button look={society.administrator_name ? "plain" : "main"} onClick={() => setOpen(true)}>
            {society.administrator_name ? m.administrator.again : m.administrator.invite}
          </Button>
        )
      )}
    </section>
  );
}

function InviteForm({ society, close }: { society: Society; close: () => void }) {
  const api = useApi();
  const saved = useSaved();
  const form = useRef<HTMLFormElement>(null);
  const [kind, setKind] = useState<"phone" | "email">("phone");
  const invite = useMutation({
    mutationFn: (values: FormData) =>
      result(
        api.POST("/platform/v1/societies/{society_id}/invite-administrator", {
          params: { path: { society_id: society.society_id } },
          body: {
            display_name: String(values.get("name")),
            contact_kind: kind,
            contact: String(values.get("contact")),
          },
        }),
      ),
    onSuccess: (updated) => {
      saved(updated);
      close();
    },
    onError: () => focusFirstError(form.current),
  });
  const errors = fieldErrors(invite.error);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    invite.mutate(new FormData(event.currentTarget));
  }

  return (
    <form ref={form} onSubmit={submit}>
      <p className="quiet">
        {m.administrator.help} {m.administrator.ignored}
      </p>
      {invite.isError && <Failure error={invite.error} />}
      <Field label={m.administrator.name} error={errors.display_name}>
        {(props) => (
          <input {...props} name="name" required minLength={2} maxLength={100} autoComplete="off" autoFocus />
        )}
      </Field>
      <fieldset>
        <legend>{m.administrator.kind}</legend>
        {(["phone", "email"] as const).map((value) => (
          <label key={value}>
            <input type="radio" name="kind" checked={kind === value} onChange={() => setKind(value)} />
            {m.administrator[value]}
          </label>
        ))}
      </fieldset>
      <Field
        key={kind}
        label={m.administrator[kind]}
        error={errors.contact}
        {...(kind === "phone" ? { help: m.administrator.phoneHelp } : {})}
      >
        {(props) => (
          <input
            {...props}
            name="contact"
            type={kind === "phone" ? "tel" : "email"}
            required
            maxLength={254}
            autoComplete="off"
          />
        )}
      </Field>
      <div className="actions">
        <Button type="submit" look="main" busy={invite.isPending}>
          {m.administrator.send}
        </Button>
        <Button onClick={close}>{m.common.cancel}</Button>
      </div>
    </form>
  );
}
