import type { Schemas } from "@hsp/api-client";
import { formatDay, formatInstant, today } from "@hsp/domain";
import { Badge, Button, Dialog, Failure, Loading } from "@hsp/ui-web";
import { Link } from "@tanstack/react-router";
import { useDeferredValue, useState } from "react";

import { S, useChange, useMay, usePages, useRead, useSocietyId } from "../app/api";
import { FormDialog, Pick, ReasonDialog, required, Text, useFormErrors } from "../app/form";
import { m } from "../i18n";
import { type Flat, UnitPicker } from "./unit-picker";

type Helper = Schemas["HelperView"];
type Show = keyof typeof m.helperPage.show;
type Step = "add" | { what: "open" | "change" | "flat" | "end" | "attendance"; helper: Helper };

export const helperSearch = (search: Record<string, unknown>): { show?: Show } =>
  typeof search.show === "string" && search.show !== "current" && search.show in m.helperPage.show
    ? { show: search.show as Show }
    : {};

const flatName = (flat: Helper["flats"][number]) => [flat.unit_label, flat.building].filter(Boolean).join(", ");

export function HelpersPage({ show = "current" }: { show?: Show | undefined }) {
  const societyId = useSocietyId();
  const [text, setText] = useState("");
  const [step, setStep] = useState<Step | null>(null);
  const q = useDeferredValue(text.trim());
  const query = usePages(["helpers", show, q], (cursor) => (api, path) =>
    api.GET(`${S}/helpers`, {
      params: { path, query: { show, limit: 50, ...(q ? { q } : {}), ...(cursor ? { cursor } : {}) } },
    }),
  );
  const { rows } = query;
  const close = () => setStep(null);
  // Back to the person whom the change was about, as they are now.
  const reopen = (helper: Helper) => setStep({ what: "open", helper });
  // After a saved change `reopen` was there first, and this leaves it alone.
  const back = () =>
    setStep((now) => (now === null || now === "add" || now.what === "open" ? now : { ...now, what: "open" }));
  const chosen = step === null || step === "add" ? null : step;
  return (
    <>
      <div className="page-head">
        <div>
          <h1>{m.helperPage.title}</h1>
          <p className="quiet">{m.helperPage.lead}</p>
        </div>
        <Button look="main" onClick={() => setStep("add")}>
          {m.helperPage.add}
        </Button>
      </div>
      <nav className="tabs" aria-label={m.helperPage.title}>
        {(Object.keys(m.helperPage.show) as Show[]).map((one) => (
          <Link
            key={one}
            to="/s/$societyId/helpers"
            params={{ societyId }}
            search={one === "current" ? {} : { show: one }}
            className="tab"
            activeOptions={{ exact: true, includeSearch: true }}
            aria-current={one === show ? "page" : undefined}
          >
            {m.helperPage.show[one]}
          </Link>
        ))}
      </nav>
      <input
        type="search"
        className="search"
        aria-label={m.helperPage.search}
        placeholder={m.helperPage.search}
        maxLength={60}
        value={text}
        onChange={(event) => setText(event.target.value)}
      />
      {query.isError && <Failure error={query.error} retry={() => void query.refetch()} />}
      {query.isPending && <Loading />}
      {rows?.length === 0 && (
        <div className="empty">
          <h2>{m.helperPage.none}</h2>
          <p>{m.helperPage.noneHelp}</p>
        </div>
      )}
      {rows && rows.length > 0 && (
        <div className="scroll">
          <table className="figures-table">
            <thead>
              <tr>
                <th scope="col">{m.helperPage.name}</th>
                <th scope="col">{m.helperPage.number}</th>
                <th scope="col">{m.helperPage.flats}</th>
                <th scope="col">{m.helperPage.here}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((helper) => (
                <tr key={helper.id}>
                  <th scope="row">
                    <button
                      type="button"
                      className="as-link"
                      aria-label={m.helperPage.open(helper.name)}
                      onClick={() => reopen(helper)}
                    >
                      {helper.name}
                    </button>
                    <span className="quiet under">{m.helperKind[helper.kind]}</span>
                  </th>
                  <td>{helper.number}</td>
                  <td>
                    {helper.ended_at ? (
                      m.helperPage.endedOn(formatDay(helper.ended_at))
                    ) : helper.flats.length === 0 ? (
                      <span className="quiet">{m.helperPage.noFlats}</span>
                    ) : (
                      helper.flats.map((flat) => (
                        <span key={flat.id} className="under">
                          {flatName(flat)}{" "}
                          {flat.status === "proposed" && <Badge tone="warn">{m.helperStatus.proposed}</Badge>}
                        </span>
                      ))
                    )}
                    {helper.ended_reason && <span className="quiet under">{helper.ended_reason}</span>}
                  </td>
                  <td className="nowrap">{helper.inside_since && formatInstant(helper.inside_since)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {query.hasNextPage && (
        <Button busy={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
      {step === "add" && (
        <FormDialog<Helper>
          title={m.helperPage.add}
          submit={m.common.add}
          close={() => setStep((now) => (now === "add" ? null : now))}
          done={reopen}
          send={(values) => (api, path) => api.POST(`${S}/helpers`, { params: { path }, body: person(values) })}
        >
          <Person />
        </FormDialog>
      )}
      {chosen?.what === "open" && <One helper={chosen.helper} go={(what, helper) => setStep({ what, helper })} close={close} />}
      {chosen?.what === "change" && (
        <FormDialog<Helper>
          title={m.helperPage.change}
          close={back}
          send={(values) => (api, path) =>
            api.PUT(`${S}/helpers/{helper_id}`, {
              params: { path: { ...path, helper_id: chosen.helper.id } },
              body: { ...person(values), version: chosen.helper.version },
            })
          }
          done={reopen}
        >
          <Person helper={chosen.helper} />
        </FormDialog>
      )}
      {chosen?.what === "flat" && (
        <AddFlat helper={chosen.helper} close={back} done={reopen} />
      )}
      {chosen?.what === "end" && (
        <ReasonDialog<Helper>
          title={m.helperPage.endOne(chosen.helper.name)}
          help={m.helperPage.endHelp}
          submit={m.helperPage.end}
          look="danger"
          close={close}
          send={(reason) => (api, path) =>
            api.POST(`${S}/helpers/{helper_id}/end`, {
              params: { path: { ...path, helper_id: chosen.helper.id } },
              body: { reason },
            })
          }
        />
      )}
      {chosen?.what === "attendance" && <Attendance helper={chosen.helper} close={back} />}
    </>
  );
}

const person = (values: FormData) => ({
  name: required(values, "name"),
  kind: required(values, "kind") as Helper["kind"],
});

function Person({ helper }: { helper?: Helper }) {
  return (
    <>
      <Text name="name" label={m.helperPage.name} required minLength={2} maxLength={100} defaultValue={helper?.name} autoFocus />
      <Pick name="kind" label={m.helperPage.kind} options={m.helperKind} defaultValue={helper?.kind ?? "maid"} />
    </>
  );
}

function One(props: { helper: Helper; go: (what: "open" | "change" | "flat" | "end" | "attendance", helper: Helper) => void; close: () => void }) {
  const { helper, go } = props;
  const looksUp = useMay("visitors.entry.read");
  const remove = useChange<Helper, string>(
    (link_id) => (api, path) => api.POST(`${S}/helper-flats/{link_id}/remove`, { params: { path: { ...path, link_id } } }),
    (saved) => go("open", saved),
  );
  return (
    <Dialog title={helper.name} close={props.close}>
      <p>
        {m.helperKind[helper.kind]}. {m.helperPage.number} <strong>{helper.number}</strong>
      </p>
      {helper.added_by && <p className="quiet">{m.helperPage.addedBy(helper.added_by, formatDay(helper.added_at))}</p>}
      {helper.ended_at ? (
        <p>
          {m.helperPage.endedOn(formatDay(helper.ended_at))}: {helper.ended_reason}
        </p>
      ) : (
        <>
          <h3>{m.helperPage.flats}</h3>
          {remove.isError && <Failure error={remove.error} />}
          {helper.flats.length === 0 && <p className="quiet">{m.helperPage.noFlats}</p>}
          <ul className="parts">
            {helper.flats.map((flat) => (
              <li key={flat.id}>
                <span>
                  {flatName(flat)}{" "}
                  <Badge tone={flat.status === "active" ? "good" : "warn"}>{m.helperStatus[flat.status]}</Badge>
                </span>
                <button
                  type="button"
                  className="as-link"
                  aria-label={m.helperPage.removeFlat(flat.unit_label)}
                  disabled={remove.isPending}
                  onClick={() => remove.mutate(flat.id)}
                >
                  {m.common.remove}
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
      <div className="actions">
        {!helper.ended_at && (
          <Button look="main" onClick={() => go("flat", helper)}>
            {m.helperPage.addFlat}
          </Button>
        )}
        {looksUp && <Button onClick={() => go("attendance", helper)}>{m.helperPage.attendance}</Button>}
        {!helper.ended_at && (
          <>
            <Button onClick={() => go("change", helper)}>{m.helperPage.change}</Button>
            <Button look="danger" onClick={() => go("end", helper)}>
              {m.helperPage.end}
            </Button>
          </>
        )}
        <Button onClick={props.close}>{m.common.close}</Button>
      </div>
    </Dialog>
  );
}

function AddFlat(props: { helper: Helper; close: () => void; done: (saved: Helper) => void }) {
  const [flat, setFlat] = useState<Flat | null>(null);
  return (
    <FormDialog<Helper>
      title={m.helperPage.addFlatTo(props.helper.name)}
      submit={m.common.add}
      close={props.close}
      done={props.done}
      send={(values) => (api, path) =>
        api.POST(`${S}/helpers/{helper_id}/flats`, {
          params: { path: { ...path, helper_id: props.helper.id } },
          body: { unit_id: flat?.id ?? "", occupancy_id: required(values, "occupancy_id") || null },
        })
      }
    >
      <p>{m.helperPage.addFlatHelp}</p>
      <UnitPicker name="unit_id" value={flat} choose={setFlat} />
      {flat && <WhichHousehold unitId={flat.id} />}
    </FormDialog>
  );
}

/** Only where the server says that several households share the flat. */
function WhichHousehold({ unitId }: { unitId: string }) {
  const errors = useFormErrors();
  const reads = useMay("property.register.read");
  const shared = Boolean(errors.occupancy_id);
  const register = useRead(
    ["register", unitId],
    (api, path) => api.GET(`${S}/units/{unit_id}/register`, { params: { path: { ...path, unit_id: unitId } } }),
    reads && shared,
  );
  const day = today();
  const homes = register.data?.occupancies.filter((one) => (!one.since || one.since <= day) && (!one.until || one.until > day));
  if (shared && !reads) return <p className="field-error">{m.fields.choose_household}</p>;
  if (!shared) return errors.unit_id ? <p className="field-error">{m.fields[errors.unit_id] ?? m.fields.other}</p> : null;
  return (
    <Pick
      name="occupancy_id"
      label={m.helperPage.household}
      help={m.helperPage.householdHelp}
      options={Object.fromEntries((homes ?? []).map((one) => [one.id, one.primary.display_name]))}
    />
  );
}

function Attendance({ helper, close }: { helper: Helper; close: () => void }) {
  const query = usePages(["helper-stays", helper.id], (cursor) => (api, path) =>
    api.GET(`${S}/helpers/{helper_id}/stays`, {
      params: { path: { ...path, helper_id: helper.id }, query: { limit: 50, ...(cursor ? { cursor } : {}) } },
    }),
  );
  return (
    <Dialog title={m.helperPage.attendanceOf(helper.name)} close={close} wide>
      <p className="quiet">{m.helperPage.attendanceHelp}</p>
      {query.isPending && <Loading />}
      {query.isError && <Failure error={query.error} retry={() => void query.refetch()} />}
      {query.rows?.length === 0 && <p>{m.helperPage.noStays}</p>}
      {query.rows && query.rows.length > 0 && (
        <div className="scroll">
          <table className="figures-table">
            <thead>
              <tr>
                <th scope="col">{m.helperPage.came}</th>
                <th scope="col">{m.helperPage.went}</th>
              </tr>
            </thead>
            <tbody>
              {query.rows.map((stay) => (
                <tr key={stay.id}>
                  <td>
                    {formatInstant(stay.entered_at)}
                    {stay.gate && <span className="quiet under">{stay.gate}</span>}
                  </td>
                  <td>
                    {stay.left_at
                      ? formatInstant(stay.left_at)
                      : stay.exit_missed
                        ? m.helperPage.missed
                        : m.helperPage.still}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {query.hasNextPage && (
        <Button busy={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
      <div className="actions">
        <Button onClick={close}>{m.common.close}</Button>
      </div>
    </Dialog>
  );
}
