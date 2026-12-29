import type { Schemas } from "@hsp/api-client";
import { formatDay, formatInstant, today } from "@hsp/domain";
import { Badge, Button, Failure, Loading } from "@hsp/ui-web";
import { Link, useNavigate } from "@tanstack/react-router";
import { useState } from "react";

import { useMay, useSocietyId } from "../app/api";
import { S, useChange, usePages, useRead } from "../app/calls";
import { entry, FormDialog, Pick, ReasonDialog, required, Text, useFormErrors } from "../app/form";
import { m } from "../i18n";
import { Children } from "./register";
import { type Flat, UnitPicker } from "./unit-picker";

type Application = Schemas["ApplicationView"];
type Status = Application["status"];
type Check = Schemas["CheckView"];

const TONE: Record<Status, "blue" | "good" | "warn" | "bad" | "plain"> = {
  draft: "plain",
  submitted: "warn",
  under_verification: "blue",
  info_requested: "warn",
  approved: "good",
  rejected: "bad",
  moved_in: "good",
  lapsed: "plain",
  withdrawn: "plain",
};
const StatusBadge = ({ status }: { status: Status }) => (
  <Badge tone={TONE[status]}>{m.tenants.status[status]}</Badge>
);

export function TenantsPage() {
  const societyId = useSocietyId();
  const mayCreate = useMay("residency.application.create");
  const [closed, setClosed] = useState(false);
  const [open, setOpen] = useState(false);
  const list = usePages(["tenants", { closed }], (cursor) => (api, path) =>
    api.GET(`${S}/tenant-applications`, {
      params: { path, query: { include_closed: closed, ...(cursor ? { cursor } : {}) } },
    }),
  );
  return (
    <>
      <div className="page-head">
        <h1>{m.tenants.title}</h1>
        {mayCreate && (
          <Button look="main" onClick={() => setOpen(true)}>
            {m.tenants.add}
          </Button>
        )}
      </div>
      <label className="tick">
        <input type="checkbox" checked={closed} onChange={(event) => setClosed(event.target.checked)} />
        {m.tenants.showClosed}
      </label>
      {list.isPending && <Loading />}
      {list.isError && <Failure error={list.error} retry={() => void list.refetch()} />}
      {list.rows?.length === 0 && (
        <div className="empty">
          <h2>{m.tenants.empty}</h2>
          <p>{m.tenants.emptyHelp}</p>
        </div>
      )}
      <ul className="choices">
        {list.rows?.map((row) => (
          <li key={row.id}>
            <Link to="/s/$societyId/tenants/$applicationId" params={{ societyId, applicationId: row.id }}>
              <span>
                <strong>{row.unit_label}</strong> {row.tenant}
                <br />
                <span className="quiet">{m.register.fromTo(formatDay(row.starts_on), formatDay(row.ends_on))}</span>
              </span>
              <StatusBadge status={row.status} />
            </Link>
          </li>
        ))}
      </ul>
      {list.hasNextPage && (
        <Button busy={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
      {open && <ApplicationDialog close={() => setOpen(false)} />}
    </>
  );
}

interface Applicant {
  key: number;
  name: string;
  relationship: Schemas["Relationship"];
  phone: string;
  email: string;
}

/** A new application, or a correction of one that has not been decided. */
function ApplicationDialog({ change, close }: { change?: Application; close: () => void }) {
  const navigate = useNavigate();
  const societyId = useSocietyId();
  const [flat, setFlat] = useState<Flat | null>(null);
  const [people, setPeople] = useState<Applicant[]>(
    change?.people.map((one, key) => ({ ...one, key, phone: "", email: "" })) ?? [
      { key: 0, name: "", relationship: "other", phone: "", email: "" },
    ],
  );
  const set = (key: number, part: Partial<Applicant>) =>
    setPeople(people.map((one) => (one.key === key ? { ...one, ...part } : one)));
  return (
    <FormDialog<Application>
      title={change ? m.tenants.change : m.tenants.add}
      wide
      close={close}
      send={(values) => (api, path) => {
        const body = {
          kind: required(values, "kind") as Application["kind"],
          starts_on: required(values, "starts_on"),
          ends_on: required(values, "ends_on"),
          agreement: entry(values, "agreement"),
          children_count: Number(values.get("children_count")),
          people: people.map(({ name, relationship, phone, email }) => ({
            name,
            relationship,
            phone: phone.trim() || null,
            email: email.trim() || null,
          })),
        };
        return change
          ? api.PUT(`${S}/tenant-applications/{application_id}`, {
              params: { path: { ...path, application_id: change.id } },
              body: { ...body, version: change.version },
            })
          : api.POST(`${S}/units/{unit_id}/tenant-applications`, {
              // Without a flat the server says so beside the field.
              params: { path: { ...path, unit_id: flat?.id ?? "none" } },
              body: { ...body, hand_in: true },
            });
      }}
      done={(saved) =>
        void navigate({
          to: "/s/$societyId/tenants/$applicationId",
          params: { societyId, applicationId: saved.id },
        })
      }
    >
      {!change && <UnitPicker name="path.unit_id" value={flat} choose={setFlat} />}
      <div className="pair">
        <Text name="starts_on" label={m.register.leaseFrom} type="date" required defaultValue={change?.starts_on ?? today()} />
        <Text name="ends_on" label={m.register.leaseTo} type="date" required defaultValue={change?.ends_on ?? ""} />
      </div>
      <div className="pair">
        <Pick
          name="kind"
          label={m.flat.kind}
          options={{ let: m.occupancy.let, company: m.occupancy.company }}
          defaultValue={change?.kind ?? "let"}
        />
        <Text
          name="agreement"
          label={m.register.agreement}
          help={m.common.optional}
          defaultValue={change?.agreement ?? ""}
        />
      </div>
      {people.map((one, place) => (
        <PersonFields
          key={one.key}
          one={one}
          place={place}
          known={change?.people[place]?.name === one.name}
          set={(part) => set(one.key, part)}
          remove={() => setPeople(people.filter((other) => other.key !== one.key))}
        />
      ))}
      <Button
        onClick={() =>
          setPeople([...people, { key: Date.now(), name: "", relationship: "spouse", phone: "", email: "" }])
        }
      >
        {m.tenants.addAdult}
      </Button>
      <div className="spaced">
        <Children count={change?.children_count ?? 0} />
      </div>
    </FormDialog>
  );
}

function PersonFields(props: {
  one: Applicant;
  place: number;
  known: boolean;
  set: (part: Partial<Applicant>) => void;
  remove: () => void;
}) {
  const { one, place, set } = props;
  const errors = useFormErrors();
  const label = place === 0 ? m.tenants.tenant : m.tenants.adult(place + 1);
  return (
    <fieldset className="person">
      <legend>{label}</legend>
      <Text
        name={`people.${place}.name`}
        label={m.people.name}
        required
        minLength={2}
        maxLength={120}
        value={one.name}
        onChange={(event) => set({ name: event.target.value })}
      />
      {place > 0 && (
        <Pick
          name={`people.${place}.relationship`}
          label={m.tenants.relationship}
          options={OTHERS}
          value={one.relationship}
          onChange={(event) => set({ relationship: event.target.value as Applicant["relationship"] })}
        />
      )}
      <Text
        name={`people.${place}.phone`}
        label={m.people.phone}
        type="tel"
        help={props.known ? m.tenants.keep : place > 0 ? m.common.optional : undefined}
        required={place === 0 && !props.known && !one.email}
        value={one.phone}
        onChange={(event) => set({ phone: event.target.value })}
      />
      <Text
        name={`people.${place}.email`}
        label={m.people.email}
        type="email"
        help={m.common.optional}
        value={one.email}
        onChange={(event) => set({ email: event.target.value })}
      />
      {place > 0 && <Button onClick={props.remove}>{m.common.remove}</Button>}
      {errors.people && place === 0 && <p className="field-error">{m.fields[errors.people] ?? m.fields.other}</p>}
    </fieldset>
  );
}

const { primary: _primary, ...OTHERS } = m.relationship;

type Step = "change" | "confirm" | "ask" | "approve" | "reject" | "withdraw" | "move-in" | "no-show";

export function TenantPage({ applicationId }: { applicationId: string }) {
  const societyId = useSocietyId();
  const may = {
    create: useMay("residency.application.create"),
    confirm: useMay("residency.application.confirm"),
    process: useMay("residency.application.process"),
    approve: useMay("residency.application.approve"),
  };
  const [step, setStep] = useState<Step | { check: Check } | null>(null);
  const query = useRead(["tenants", applicationId], (api, path) =>
    api.GET(`${S}/tenant-applications/{application_id}`, {
      params: { path: { ...path, application_id: applicationId } },
    }),
  );
  const handIn = useChange(() => (api, path) =>
    api.POST(`${S}/tenant-applications/{application_id}/hand-in`, {
      params: { path: { ...path, application_id: applicationId } },
    }),
  );
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const row = query.data;
  const is = (...states: Status[]) => states.includes(row.status);
  const close = () => setStep(null);
  const at = (path: { society_id: string }) => ({ path: { ...path, application_id: row.id } });
  const ready = row.checks.every((check) => check.state !== "pending");
  return (
    <>
      <Link to="/s/$societyId/tenants" params={{ societyId }} className="back">
        {m.tenants.title}
      </Link>
      <div className="page-head">
        <h1>{m.tenants.heading(row.tenant, row.unit_label)}</h1>
        <StatusBadge status={row.status} />
      </div>
      {handIn.isError && <Failure error={handIn.error} />}
      <section className="panel next">
        <h2>{m.tenants.next}</h2>
        <p>{is("under_verification") && ready ? m.tenants.readyToDecide : m.tenants.nextStep[row.status]}</p>
        <div className="actions">
          {is("draft", "info_requested") && may.create && (
            <>
              <Button look="main" busy={handIn.isPending} onClick={() => handIn.mutate()}>
                {m.tenants.handIn}
              </Button>
              <Button onClick={() => setStep("change")}>{m.common.change}</Button>
            </>
          )}
          {is("submitted") && may.confirm && (
            <Button look="main" onClick={() => setStep("confirm")}>
              {m.tenants.confirm}
            </Button>
          )}
          {is("under_verification") && may.approve && ready && (
            <Button look="main" onClick={() => setStep("approve")}>
              {m.common.agree}
            </Button>
          )}
          {is("under_verification") && may.approve && (
            <Button look="danger" onClick={() => setStep("reject")}>
              {m.common.refuse}
            </Button>
          )}
          {is("under_verification") && may.process && (
            <Button onClick={() => setStep("ask")}>{m.tenants.ask}</Button>
          )}
          {is("approved") && may.process && (
            <>
              <Button look="main" onClick={() => setStep("move-in")}>
                {m.tenants.moveIn}
              </Button>
              <Button onClick={() => setStep("no-show")}>{m.tenants.noShow}</Button>
            </>
          )}
          {is("draft", "submitted", "under_verification", "info_requested") && may.create && (
            <Button onClick={() => setStep("withdraw")}>{m.tenants.withdraw}</Button>
          )}
        </div>
      </section>
      <div className="columns">
        <div>
          {row.checks.length > 0 && (
            <section className="panel">
              <h2>{m.tenants.checks}</h2>
              <ul className="rows">
                {row.checks.map((check) => (
                  <li key={check.kind}>
                    <span>{m.tenants.check[check.kind]}</span>
                    <span className="row-actions">
                      <Badge tone={check.state === "pending" ? "warn" : check.state === "done" ? "good" : "plain"}>
                        {m.tenants.checkState[check.state]}
                      </Badge>
                      {is("under_verification", "info_requested") && may.process && (
                        <Button
                          aria-label={`${m.common.change} ${m.tenants.check[check.kind]}`}
                          onClick={() => setStep({ check })}
                        >
                          {m.common.change}
                        </Button>
                      )}
                    </span>
                    {check.note && <span className="quiet">{check.note}</span>}
                  </li>
                ))}
              </ul>
            </section>
          )}
          <section className="panel">
            <h2>{m.tenants.people}</h2>
            <ul className="rows">
              {row.people.map((one, place) => (
                <li key={one.name}>
                  <strong>{one.name}</strong>
                  <span>{place === 0 ? m.tenants.tenant : m.relationship[one.relationship]}</span>
                  <span className="quiet">{one.contact_hints.join(", ")}</span>
                </li>
              ))}
            </ul>
            {row.children_count > 0 && <p>{m.register.children(row.children_count)}</p>}
          </section>
        </div>
        <div>
          <section className="panel">
            <h2>{m.register.lease}</h2>
            <dl className="facts">
              <dt>{m.unitPicker.flat}</dt>
              <dd>
                <Link to="/s/$societyId/flats/$unitId" params={{ societyId, unitId: row.unit_id }}>
                  {row.unit_label}
                </Link>
              </dd>
              <dt>{m.register.leaseFrom}</dt>
              <dd>{formatDay(row.starts_on)}</dd>
              <dt>{m.register.leaseTo}</dt>
              <dd>{formatDay(row.ends_on)}</dd>
              <dt>{m.register.agreement}</dt>
              <dd>{row.agreement ?? m.common.notSet}</dd>
              <dt>{m.tenants.owner}</dt>
              <dd>
                {row.confirmed_at ? m.tenants.ownerAgreed(formatInstant(row.confirmed_at)) : m.tenants.ownerOpen}
                {row.confirmation_document && ` (${row.confirmation_document})`}
              </dd>
            </dl>
          </section>
          <section className="panel">
            <h2>{m.tenants.history}</h2>
            <ul className="rows">
              {row.steps.map((one) => (
                <li key={one.at}>
                  <span>{m.tenants.status[one.status]}</span>
                  <span className="quiet">
                    {formatInstant(one.at)}
                    {one.reason && `. ${one.reason}`}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        </div>
      </div>
      {step === "change" && <ApplicationDialog change={row} close={close} />}
      {step === "confirm" && (
        <FormDialog
          title={m.tenants.confirm}
          submit={m.common.save}
          close={close}
          send={(values) => (api, path) =>
            api.POST(`${S}/tenant-applications/{application_id}/confirm`, {
              params: at(path),
              body: { document: entry(values, "document") },
            })
          }
        >
          <p>{m.tenants.confirmHelp}</p>
          <Text name="document" label={m.tenants.letter} required autoFocus />
        </FormDialog>
      )}
      {(step === "ask" || step === "approve" || step === "reject" || step === "withdraw" || step === "no-show") && (
        <ReasonDialog
          title={m.tenants.steps[step]}
          help={m.tenants.stepHelp[step]}
          submit={m.common.save}
          close={close}
          send={(reason) => (api, path) =>
            api.POST(`${S}/tenant-applications/{application_id}/${step}`, { params: at(path), body: { reason } })
          }
        />
      )}
      {step === "move-in" && (
        <FormDialog
          title={m.tenants.moveIn}
          close={close}
          send={(values) => (api, path) =>
            api.POST(`${S}/tenant-applications/{application_id}/move-in`, {
              params: at(path),
              body: { on: required(values, "on"), note: entry(values, "note") },
            })
          }
        >
          <Text
            name="on"
            label={m.common.on}
            type="date"
            required
            defaultValue={row.starts_on > today() ? row.starts_on : today()}
          />
          <Text name="note" label={m.registers.note} help={m.common.optional} />
        </FormDialog>
      )}
      {step !== null && typeof step === "object" && (
        <FormDialog
          title={m.tenants.check[step.check.kind]}
          close={close}
          send={(values) => (api, path) =>
            api.PUT(`${S}/tenant-applications/{application_id}/checks`, {
              params: at(path),
              body: {
                kind: step.check.kind,
                state: required(values, "state") as Check["state"],
                note: entry(values, "note"),
              },
            })
          }
        >
          <Pick
            name="state"
            label={m.tenants.result}
            options={m.tenants.checkState}
            defaultValue={step.check.state === "pending" ? "done" : step.check.state}
          />
          <Text
            name="note"
            label={m.registers.note}
            help={m.tenants.noteHelp}
            defaultValue={step.check.note ?? ""}
          />
        </FormDialog>
      )}
    </>
  );
}
