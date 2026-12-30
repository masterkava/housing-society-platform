import type { Schemas } from "@hsp/api-client";
import { fieldErrors, formatDay, formatMoney, result, today } from "@hsp/domain";
import { Button, Dialog, Failure, Field, Loading } from "@hsp/ui-web";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { type FormEvent, useState } from "react";

import { useApi, useMay, useSocietyId } from "../app/api";
import { entry } from "../app/form";
import { m } from "../i18n";
import { FlatPapers } from "./documents";
import { asTree, placeOf, useNodes } from "./queries";
import { FlatRegister } from "./register";

type Detail = Schemas["UnitDetail"];

export function FlatPage({ unitId }: { unitId: string }) {
  const api = useApi();
  const society_id = useSocietyId();
  const seesRegister = useMay("property.register.read");
  const seesPapers = useMay("documents.flat.read");
  const query = useQuery({
    queryKey: [society_id, "structure", "unit", unitId],
    queryFn: () =>
      result(
        api.GET("/api/v1/societies/{society_id}/units/{unit_id}", {
          params: { path: { society_id, unit_id: unitId } },
        }),
      ),
  });
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const unit = query.data;
  return (
    <>
      <Link
        to="/s/$societyId/buildings"
        params={{ societyId: society_id }}
        search={unit.node_id ? { node: unit.node_id } : {}}
        className="back"
      >
        {m.buildings.title}
      </Link>
      <h1>{unit.label}</h1>
      <div className="columns">
        <div>{seesRegister && <FlatRegister unitId={unit.id} />}</div>
        <div>
          <Details unit={unit} />
          <Measurements unit={unit} />
          {seesPapers && <FlatPapers unit={unit} />}
        </div>
      </div>
    </>
  );
}

function useSaved() {
  const queries = useQueryClient();
  const society_id = useSocietyId();
  return (unit: Detail) => {
    queries.setQueryData([society_id, "structure", "unit", unit.id], unit);
    void queries.invalidateQueries({ queryKey: [society_id, "structure"] });
  };
}

function Details({ unit }: { unit: Detail }) {
  const nodes = useNodes().data ?? [];
  const mayManage = useMay("society.structure.manage");
  const [open, setOpen] = useState(false);
  return (
    <section className="panel">
      <h2>{m.flat.details}</h2>
      <dl className="facts">
        <dt>{m.flat.kind}</dt>
        <dd>{m.unitKind[unit.kind]}</dd>
        <dt>{m.flat.building}</dt>
        <dd>{placeOf(nodes, unit.node_id) || m.buildings.whole}</dd>
        <dt>{m.flat.floor}</dt>
        <dd>{unit.floor_label ?? m.common.notSet}</dd>
        <dt>{m.flat.cost}</dt>
        <dd>{unit.construction_cost ? formatMoney(unit.construction_cost) : m.common.notSet}</dd>
      </dl>
      {mayManage && !unit.ended_on && <Button onClick={() => setOpen(true)}>{m.flat.edit}</Button>}
      {open && <EditDialog unit={unit} close={() => setOpen(false)} />}
    </section>
  );
}

function EditDialog({ unit, close }: { unit: Detail; close: () => void }) {
  const api = useApi();
  const society_id = useSocietyId();
  const nodes = useNodes().data ?? [];
  const saved = useSaved();
  const save = useMutation({
    mutationFn: (values: FormData) =>
      result(
        api.PUT("/api/v1/societies/{society_id}/units/{unit_id}", {
          params: { path: { society_id, unit_id: unit.id } },
          body: {
            version: unit.version,
            label: String(values.get("label")),
            kind: String(values.get("kind")) as Detail["kind"],
            node_id: entry(values, "node"),
            floor_label: entry(values, "floor"),
            construction_cost: entry(values, "cost"),
          },
        }),
      ),
    onSuccess: (updated) => {
      saved(updated);
      close();
    },
  });
  const errors = fieldErrors(save.error);
  return (
    <Dialog title={m.flat.editTitle} close={close}>
      <form
        onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          save.mutate(new FormData(event.currentTarget));
        }}
      >
        {save.isError && <Failure error={save.error} />}
        <div className="pair">
          <Field label={m.flat.number} error={errors.label}>
            {(field) => <input {...field} name="label" required maxLength={40} defaultValue={unit.label} />}
          </Field>
          <Field label={m.flat.floor} help={m.common.optional} error={errors.floor_label}>
            {(field) => <input {...field} name="floor" maxLength={40} defaultValue={unit.floor_label ?? ""} />}
          </Field>
        </div>
        <Field label={m.flat.kind}>
          {(field) => (
            <select {...field} name="kind" defaultValue={unit.kind}>
              {Object.entries(m.unitKind).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label={m.flat.building} error={errors.node_id}>
          {(field) => (
            <select {...field} name="node" defaultValue={unit.node_id ?? ""}>
              <option value="">{m.buildings.whole}</option>
              {asTree(nodes).map(({ node }) => (
                <option key={node.id} value={node.id}>
                  {placeOf(nodes, node.id)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label={m.flat.cost} help={m.flat.costHelp} error={errors.construction_cost}>
          {(field) => (
            <input
              {...field}
              name="cost"
              inputMode="decimal"
              pattern="[0-9]+(\.[0-9]{1,2})?"
              defaultValue={unit.construction_cost ?? ""}
            />
          )}
        </Field>
        <div className="actions">
          <Button type="submit" look="main" busy={save.isPending}>
            {m.common.save}
          </Button>
          <Button onClick={close}>{m.common.cancel}</Button>
        </div>
      </form>
    </Dialog>
  );
}

function Measurements({ unit }: { unit: Detail }) {
  const mayManage = useMay("society.structure.manage");
  const [open, setOpen] = useState(false);
  return (
    <section className="panel">
      <h2>{m.flat.areas}</h2>
      <p className="quiet">{m.flat.areasHelp}</p>
      {unit.measurements.length === 0 && <p>{m.flat.noAreas}</p>}
      <ul className="rows">
        {unit.measurements.map((row) => (
          <li key={`${row.kind}${row.valid_from}`} className={row.valid_until ? "past" : ""}>
            <span>{m.measurement[row.kind]}</span>
            <strong>
              {row.value} {m.measuredIn[row.measured_in]}
            </strong>
            <span className="quiet">
              {row.source}.{" "}
              {row.valid_until ? m.flat.until(formatDay(row.valid_until)) : row.valid_from && m.flat.since(formatDay(row.valid_from))}
            </span>
          </li>
        ))}
      </ul>
      {mayManage && !unit.ended_on && <Button onClick={() => setOpen(true)}>{m.flat.measure}</Button>}
      {open && <MeasureDialog unit={unit} close={() => setOpen(false)} />}
    </section>
  );
}

function MeasureDialog({ unit, close }: { unit: Detail; close: () => void }) {
  const api = useApi();
  const society_id = useSocietyId();
  const saved = useSaved();
  const save = useMutation({
    mutationFn: (values: FormData) =>
      result(
        api.POST("/api/v1/societies/{society_id}/units/{unit_id}/measurements", {
          params: { path: { society_id, unit_id: unit.id } },
          body: {
            kind: String(values.get("kind")) as Schemas["MeasurementInput"]["kind"],
            value: String(values.get("value")),
            source: String(values.get("source")),
            valid_from: String(values.get("from")),
          },
        }),
      ),
    onSuccess: (updated) => {
      saved(updated);
      close();
    },
  });
  const errors = fieldErrors(save.error);
  return (
    <Dialog title={m.flat.measure} close={close}>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          save.mutate(new FormData(event.currentTarget));
        }}
      >
        {save.isError && <Failure error={save.error} />}
        <Field label={m.flat.what}>
          {(field) => (
            <select {...field} name="kind">
              {Object.entries(m.measurement).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          )}
        </Field>
        <div className="pair">
          <Field label={m.flat.value} error={errors.value}>
            {(field) => (
              <input {...field} name="value" required inputMode="decimal" pattern="[0-9]+(\.[0-9]+)?" autoFocus />
            )}
          </Field>
          <Field label={m.flat.from} error={errors.valid_from}>
            {(field) => <input {...field} name="from" type="date" required defaultValue={today()} />}
          </Field>
        </div>
        <Field label={m.flat.source} help={m.flat.sourceHelp} error={errors.source}>
          {(field) => <input {...field} name="source" required maxLength={200} />}
        </Field>
        <div className="actions">
          <Button type="submit" look="main" busy={save.isPending}>
            {m.common.save}
          </Button>
          <Button onClick={close}>{m.common.cancel}</Button>
        </div>
      </form>
    </Dialog>
  );
}
