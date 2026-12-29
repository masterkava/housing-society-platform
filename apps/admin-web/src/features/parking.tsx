import type { Schemas } from "@hsp/api-client";
import { formatDay, today } from "@hsp/domain";
import { Button, Failure, Loading } from "@hsp/ui-web";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { useMay, useSocietyId } from "../app/api";
import { S, useChange, useRead } from "../app/calls";
import { entry, FormDialog, Pick, required, Text } from "../app/form";
import { m } from "../i18n";
import { asTree, placeOf, useNodes } from "./queries";
import { type Flat, UnitPicker } from "./unit-picker";

type Slot = Schemas["SlotView"];

export function ParkingPage() {
  const societyId = useSocietyId();
  const mayManage = useMay("property.parking.manage");
  const nodes = useNodes().data ?? [];
  const [step, setStep] = useState<{ slot: Slot; what: "allot" | "release" } | "add" | null>(null);
  const [flat, setFlat] = useState<Flat | null>(null);
  const query = useRead(["register", "parking"], (api, path) =>
    api.GET(`${S}/parking-slots`, { params: { path } }),
  );
  const remove = useChange<unknown, string>((slot_id) => (api, path) =>
    api.POST(`${S}/parking-slots/{slot_id}/remove`, { params: { path: { ...path, slot_id } } }),
  );
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const slots = query.data.items;
  const close = () => {
    setStep(null);
    setFlat(null);
  };
  return (
    <>
      <div className="page-head">
        <div>
          <h1>{m.parking.title}</h1>
          {slots.length > 0 && (
            <p className="quiet">{m.parking.count(slots.length, slots.filter((slot) => !slot.unit_id).length)}</p>
          )}
        </div>
        {mayManage && (
          <Button look="main" onClick={() => setStep("add")}>
            {m.parking.add}
          </Button>
        )}
      </div>
      {remove.isError && <Failure error={remove.error} />}
      {slots.length === 0 && (
        <div className="empty">
          <h2>{m.parking.empty}</h2>
          <p>{m.parking.emptyHelp}</p>
        </div>
      )}
      <ul className="bays">
        {slots.map((slot) => (
          <li key={slot.id} className={slot.unit_id ? "taken" : ""}>
            <strong>{slot.label}</strong>
            <span className="quiet">
              {[m.slotKind[slot.kind], placeOf(nodes, slot.node_id)].filter(Boolean).join(", ")}
            </span>
            {slot.unit_id ? (
              <span>
                <Link to="/s/$societyId/flats/$unitId" params={{ societyId, unitId: slot.unit_id }}>
                  {slot.unit_label}
                </Link>{" "}
                <span className="quiet">{slot.since && m.flat.since(formatDay(slot.since))}</span>
              </span>
            ) : (
              <span>{m.parking.free}</span>
            )}
            {mayManage && (
              <span className="row-actions">
                {slot.unit_id ? (
                  <button type="button" className="as-link" onClick={() => setStep({ slot, what: "release" })}>
                    {m.parking.release}
                  </button>
                ) : (
                  <>
                    <button type="button" className="as-link" onClick={() => setStep({ slot, what: "allot" })}>
                      {m.parking.allot}
                    </button>
                    <button
                      type="button"
                      className="as-link"
                      aria-label={m.register.removeOne(slot.label)}
                      onClick={() => remove.mutate(slot.id)}
                    >
                      {m.common.remove}
                    </button>
                  </>
                )}
              </span>
            )}
          </li>
        ))}
      </ul>
      {step === "add" && (
        <FormDialog
          title={m.parking.add}
          submit={m.common.add}
          close={close}
          send={(values) => (api, path) => {
            const [from, to] = [Number(values.get("from")), Number(values.get("to"))];
            return api.POST(`${S}/parking-slots`, {
              params: { path },
              body: {
                items: Array.from({ length: Math.min(Math.max(to - from + 1, 1), 300) }, (_, i) => ({
                  label: `${required(values, "prefix")}${from + i}`,
                  kind: required(values, "kind") as Slot["kind"],
                  node_id: entry(values, "node"),
                })),
              },
            });
          }}
        >
          <Text name="prefix" label={m.addFlats.prefix} help={m.parking.prefixHelp} maxLength={20} autoFocus />
          <div className="pair">
            <Text name="from" label={m.parking.from} type="number" min={1} max={9999} required defaultValue={1} />
            <Text name="to" label={m.parking.to} type="number" min={1} max={9999} required defaultValue={10} />
          </div>
          <div className="pair">
            <Pick name="kind" label={m.flat.kind} options={m.slotKind} />
            <Pick
              name="node"
              label={m.flat.building}
              options={{
                "": m.buildings.whole,
                ...Object.fromEntries(asTree(nodes).map(({ node }) => [node.id, placeOf(nodes, node.id)])),
              }}
            />
          </div>
        </FormDialog>
      )}
      {step !== null && typeof step === "object" && step.what === "allot" && (
        <FormDialog
          title={m.parking.allotTitle(step.slot.label)}
          submit={m.parking.allot}
          close={close}
          send={(values) => (api, path) =>
            api.POST(`${S}/parking-slots/{slot_id}/allot`, {
              params: { path: { ...path, slot_id: step.slot.id } },
              body: { unit_id: flat?.id ?? "", since: required(values, "since") },
            })
          }
        >
          <UnitPicker name="unit_id" value={flat} choose={setFlat} />
          <Text name="since" label={m.common.since} type="date" required defaultValue={today()} />
        </FormDialog>
      )}
      {step !== null && typeof step === "object" && step.what === "release" && (
        <FormDialog
          title={m.parking.releaseTitle(step.slot.label, step.slot.unit_label ?? "")}
          submit={m.parking.release}
          close={close}
          send={(values) => (api, path) =>
            api.POST(`${S}/parking-slots/{slot_id}/release`, {
              params: { path: { ...path, slot_id: step.slot.id } },
              body: { on: required(values, "on"), reason: required(values, "reason") },
            })
          }
        >
          <Text name="on" label={m.parking.releasedOn} type="date" required defaultValue={today()} />
          <Text name="reason" label={m.common.reason} required minLength={3} />
        </FormDialog>
      )}
    </>
  );
}
