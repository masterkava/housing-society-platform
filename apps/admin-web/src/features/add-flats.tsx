import type { Schemas } from "@hsp/api-client";
import { result } from "@hsp/domain";
import { Button, Dialog, Failure, Field } from "@hsp/ui-web";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { type Node, useApi, useSocietyId } from "../app/api";
import { m } from "../i18n";
import { Storeys } from "./facade";

type NewUnit = Schemas["UnitInput"];
type Kind = NonNullable<NewUnit["kind"]>;

export const MOST = 300;

export interface Plan {
  prefix: string;
  from: number;
  to: number;
  perFloor: number;
  kind: Kind;
}

/** Floor 1 gives 101, 102 and so on. The ground floor gives 001, as most Indian buildings do. */
export function planFlats(plan: Plan, nodeId: string): NewUnit[] {
  const units: NewUnit[] = [];
  for (let floor = plan.from; floor <= plan.to && units.length <= MOST; floor++)
    for (let number = 1; number <= plan.perFloor; number++)
      units.push({
        label: `${plan.prefix}${floor}${String(number).padStart(2, "0")}`.trim(),
        kind: plan.kind,
        node_id: nodeId,
        floor_label: floor === 0 ? m.addFlats.ground : String(floor),
      });
  return units;
}

/** "Tower A" and "A wing" suggest "A-". */
export function suggestPrefix(name: string): string {
  const letter = name.split(/\s+/).find((word) => /^[A-Z0-9]{1,2}$/.test(word));
  return letter ? `${letter}-` : "";
}

export function AddFlats({ node, close }: { node: Node; close: () => void }) {
  const api = useApi();
  const society_id = useSocietyId();
  const queries = useQueryClient();
  const [plan, setPlan] = useState<Plan>({
    prefix: suggestPrefix(node.name),
    from: 1,
    to: 4,
    perFloor: 4,
    kind: "flat",
  });
  const units = planFlats(plan, node.id);
  const problem =
    plan.to < plan.from ? m.addFlats.wrongFloors : units.length > MOST ? m.addFlats.tooMany : null;
  const add = useMutation({
    mutationFn: () =>
      result(
        api.POST("/api/v1/societies/{society_id}/units", {
          params: { path: { society_id } },
          body: { items: units },
        }),
      ),
    onSuccess: async () => {
      await queries.invalidateQueries({ queryKey: [society_id, "structure"] });
      close();
    },
  });
  const number = (name: "from" | "to" | "perFloor", label: string, min: number, max: number, help?: string) => (
    <Field label={label} {...(help ? { help } : {})}>
      {(field) => (
        <input
          {...field}
          type="number"
          required
          min={min}
          max={max}
          value={Number.isNaN(plan[name]) ? "" : plan[name]}
          onChange={(event) => setPlan({ ...plan, [name]: event.target.valueAsNumber })}
        />
      )}
    </Field>
  );
  const floors = [...Map.groupBy(units.slice(0, MOST), (unit) => unit.floor_label!)].reverse();
  return (
    <Dialog title={m.addFlats.title(node.name)} close={close} wide>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          add.mutate();
        }}
      >
        {add.isError && <Failure error={add.error} />}
        <div className="pair">
          <Field label={m.addFlats.prefix} help={m.addFlats.prefixHelp}>
            {(field) => (
              <input
                {...field}
                maxLength={20}
                value={plan.prefix}
                onChange={(event) => setPlan({ ...plan, prefix: event.target.value })}
              />
            )}
          </Field>
          <Field label={m.addFlats.kind}>
            {(field) => (
              <select
                {...field}
                value={plan.kind}
                onChange={(event) => setPlan({ ...plan, kind: event.target.value as Kind })}
              >
                {Object.entries(m.unitKind).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            )}
          </Field>
        </div>
        <div className="pair">
          {number("from", m.addFlats.from, 0, 99, m.addFlats.floorHelp)}
          {number("to", m.addFlats.to, 0, 99)}
          {number("perFloor", m.addFlats.perFloor, 1, 40)}
        </div>
        {problem ? (
          <p className="notice bad" role="alert">
            {problem}
          </p>
        ) : (
          units.length > 0 && (
            <>
              <p role="status">{m.addFlats.preview(units.length, units[0]!.label, units.at(-1)!.label)}</p>
              <div className="preview">
                <Storeys
                  rows={floors.map(([floor, flats]) => ({
                    floor,
                    flats: flats.map((unit) => (
                      <span key={unit.label} className="window">
                        {unit.label}
                      </span>
                    )),
                  }))}
                />
              </div>
            </>
          )
        )}
        <div className="actions">
          <Button type="submit" look="main" busy={add.isPending} disabled={Boolean(problem) || units.length === 0}>
            {m.addFlats.save(units.length)}
          </Button>
          <Button onClick={close}>{m.common.cancel}</Button>
        </div>
      </form>
    </Dialog>
  );
}
