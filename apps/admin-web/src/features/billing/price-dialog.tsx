import type { Schemas } from "@hsp/api-client";
import { ApiError, fieldErrors, howCharged, spanName, today } from "@hsp/domain";
import { Button, Dialog, Failure, Field } from "@hsp/ui-web";
import { useState } from "react";

import { S, useChange } from "../../app/api";
import { entry, FormErrors, Pick, required, Text } from "../../app/form";
import { m } from "../../i18n";
import { Figure, typedAmount } from "../books/shared";
import { useNodes, useUnits } from "../queries";
import { plainPercent } from "./bill";
import { AREAS, INLETS, type Method, type Price, readList, type Rule } from "./rules";
import { type Head, monthOptions } from "./shared";

type Input = Schemas["ChargePriceInput"];
type Preview = Schemas["PreviewView"];
type Applies = Schemas["AppliesTo"];

/** What the server names the fields of a rule: `rule.fixed.amount`. A wish about two fields
 * together comes without the method. */
const named = (method: Method, field: string) => `rule.${method}.${field}`;

function readRule(method: Method, values: FormData, steps: number, flats: Map<string, string>): Rule {
  const amount = (field: string) => typedAmount(required(values, named(method, field)));
  const text = (field: string) => required(values, named(method, field));
  switch (method) {
    case "fixed":
      return { method, amount: amount("amount") };
    case "shared": {
      const by = text("by");
      const weights =
        by === "equal"
          ? []
          : by === "inlets"
            ? INLETS.map((measure) => ({ measure, factor: amount(measure) })).filter((one) => one.factor !== "0")
            : [{ measure: by as (typeof AREAS)[number], factor: "1" }];
      return { method, total: amount("total"), weights };
    }
    case "area":
      return { method, rate: amount("rate"), measure: text("measure") as (typeof AREAS)[number] };
    case "quantity":
      return {
        method,
        fixed: amount("fixed"),
        counted: text("counted") as Schemas["ByQuantity-Input"]["counted"],
        bands: Array.from({ length: steps }, (_, place) => ({
          up_to: entry(values, named(method, `bands.${place}.up_to`)),
          rate: amount(`bands.${place}.rate`),
        })),
      };
    case "percentage":
      return { method, percent: amount("percent"), of_head_id: entry(values, named(method, "of_head_id")) };
    case "listed":
      return { method, amounts: readList(text("amounts"), flats).amounts };
  }
}

/** A price is looked at flat by flat before it is saved, because nobody can check a rule by reading it. */
export function PriceDialog({ head, heads, close }: { head: Head; heads: Head[]; close: () => void }) {
  const before = head.prices[0];
  const [method, setMethod] = useState<Method>(before?.rule.method ?? "fixed");
  const [input, setInput] = useState<Input | null>(null);
  const [unread, setUnread] = useState<string | null>(null);
  const nodes = useNodes().data ?? [];
  const units = useUnits(undefined, method === "listed").data ?? [];
  const flats = new Map(units.map((unit) => [unit.label.toLowerCase(), unit.id]));
  const path = (society: { society_id: string }) => ({ path: { ...society, head_id: head.id } });
  const preview = useChange<Preview, Input>((body) => (api, society) =>
    api.POST(`${S}/charge-heads/{head_id}/preview`, { params: path(society), body: { ...body, months: 1 } }),
  );
  const save = useChange<Head, Input>(
    (body) => (api, society) => api.POST(`${S}/charge-heads/{head_id}/prices`, { params: path(society), body }),
    close,
  );
  const stale = () => {
    preview.reset();
    save.reset();
    setInput(null);
  };
  const [steps, setSteps] = useState(before?.rule.method === "quantity" ? before.rule.bands.length : 1);
  // The server names a missing confirmation as a field, and the preview has shown the same warning.
  const warnings = preview.data?.departures ?? [];
  const errors = fieldErrors(preview.error ?? save.error);
  const failed = preview.error ?? save.error;
  const known = !(failed instanceof ApiError && failed.code === "billing.departs_from_state_rules");
  return (
    <Dialog title={m.charges.priceTitle(head.name)} close={close} wide>
      <form
        onChange={(event) => {
          if ((event.target as EventTarget & { name: string }).name !== "accepted") stale();
        }}
        onSubmit={(event) => {
          event.preventDefault();
          const values = new FormData(event.currentTarget);
          if (input) {
            save.mutate({ ...input, accepted: values.get("accepted") ? warnings : [] });
            return;
          }
          if (method === "listed") {
            const { wrong } = readList(required(values, named(method, "amounts")), flats);
            setUnread(wrong[0] ?? null);
            if (wrong.length) return;
          }
          const body: Input = {
            starts_on: required(values, "starts_on"),
            ends_on: entry(values, "ends_on"),
            per: required(values, "per") as Input["per"],
            rule: readRule(method, values, steps, flats),
            applies_to: {
              node_ids: values.getAll("node_ids").map(String),
              unit_kinds: before?.applies_to.unit_kinds ?? [],
              occupancy: entry(values, "occupancy") as Applies["occupancy"] & string,
              only_with_lift: values.get("only_with_lift") === "on",
            },
            decision: required(values, "decision"),
            accepted: [],
          };
          preview.mutate(body, { onSuccess: () => setInput(body) });
        }}
      >
        {failed && known && <Failure error={failed} />}
        <FormErrors value={errors}>
          <div className="pair">
            <Pick
              name="starts_on"
              label={m.charges.startsOn}
              options={monthOptions(today(), 11, 12)}
              defaultValue={`${today().slice(0, 7)}-01`}
            />
            <Pick name="per" label={m.charges.per} options={m.charges.pers} defaultValue={before?.per ?? "month"} />
          </div>
          <Pick
            name="method"
            label={m.charges.method}
            options={m.charges.methods}
            value={method}
            onChange={(event) => setMethod(event.target.value as Method)}
          />
          <RuleFields
            key={method}
            method={method}
            before={before?.rule}
            others={heads.filter((one) => one.id !== head.id && one.active)}
            steps={steps}
            setSteps={(count) => {
              stale();
              setSteps(count);
            }}
          />
          {unread && <p className="field-error">{m.charges.listWrong(unread)}</p>}
          <details open={before?.applies_to.occupancy != null || (before?.applies_to.node_ids.length ?? 0) > 0}>
            <summary>{m.charges.who}</summary>
            <Pick
              name="occupancy"
              label={m.charges.occupancy}
              options={m.charges.occupancies}
              defaultValue={before?.applies_to.occupancy ?? ""}
            />
            <fieldset>
              <legend>{m.charges.buildings}</legend>
              <p className="quiet">{m.charges.everyBuilding}</p>
              {nodes.map((node) => (
                <label className="tick" key={node.id}>
                  <input
                    type="checkbox"
                    name="node_ids"
                    value={node.id}
                    defaultChecked={before?.applies_to.node_ids.includes(node.id) ?? false}
                  />
                  {node.name}
                </label>
              ))}
            </fieldset>
            <label className="tick">
              <input type="checkbox" name="only_with_lift" defaultChecked={before?.applies_to.only_with_lift ?? false} />
              {m.charges.lift}
            </label>
            <Text name="ends_on" label={m.charges.endsOn} help={m.charges.endsOnHelp} type="date" />
          </details>
          <Text name="decision" label={m.charges.decision} required minLength={3} maxLength={500} />
        </FormErrors>
        {input && preview.data && (
          <PreviewTable preview={preview.data} input={input} />
        )}
        {input && warnings.length > 0 && (
          <div className="notice warn">
            <p>
              <strong>{m.charges.warning}</strong>
            </p>
            {warnings.map((one) => (
              <p key={one}>{m.charges.departures[one]}</p>
            ))}
            <label className="tick">
              <input type="checkbox" name="accepted" required />
              {m.charges.accept}
            </label>
          </div>
        )}
        <div className="actions">
          <Button type="submit" look="main" busy={preview.isPending || save.isPending}>
            {input ? m.common.save : m.charges.look}
          </Button>
          <Button onClick={close}>{m.common.cancel}</Button>
        </div>
      </form>
    </Dialog>
  );
}

function PreviewTable({ preview, input }: { preview: Preview; input: Input }) {
  return (
    <section className="preview-table" aria-label={m.charges.preview}>
      <table className="figures-table">
        <caption>
          {m.charges.preview}. <span className="quiet">{m.charges.forMonths(spanName(input.starts_on))}</span>
        </caption>
        <tbody>
          {preview.lines.map((line) => (
            <tr key={line.unit_id}>
              <th scope="row">{line.flat}</th>
              <td className="quiet">{howCharged(line.inputs)}</td>
              {line.amount === null ? (
                <td className="field-error">{m.bills.problem[line.problem ?? ""]}</td>
              ) : (
                <Figure of={line.amount} />
              )}
            </tr>
          ))}
          {preview.lines.length === 0 && (
            <tr>
              <td colSpan={3}>{m.charges.nobody}</td>
            </tr>
          )}
        </tbody>
        <tfoot>
          <tr className="sum last">
            <th scope="row" colSpan={2}>
              {m.charges.all}
            </th>
            <Figure of={preview.total} />
          </tr>
        </tfoot>
      </table>
    </section>
  );
}

function RuleFields({
  method,
  before,
  others,
  steps,
  setSteps,
}: {
  method: Method;
  before: Price["rule"] | undefined;
  others: Head[];
  steps: number;
  setSteps: (count: number) => void;
}) {
  const [by, setBy] = useState<string>(() => {
    const first = before?.method === "shared" ? before.weights[0]?.measure : undefined;
    return !first ? "equal" : first.startsWith("water") ? "inlets" : first;
  });
  const amount = (field: string, label: string, start = "") => (
    <Text
      name={named(method, field)}
      label={label}
      inputMode="decimal"
      required
      maxLength={24}
      defaultValue={start && plainPercent(start)}
    />
  );
  switch (method) {
    case "fixed":
      return amount("amount", m.charges.amount, before?.method === method ? before.amount : "");
    case "shared":
      return (
        <>
          <div className="pair">
            {amount("total", m.charges.total, before?.method === method ? before.total : "")}
            <Pick
              name={named(method, "by")}
              label={m.charges.shareBy}
              options={m.charges.shareBys}
              value={by}
              onChange={(event) => setBy(event.target.value)}
            />
          </div>
          {by === "inlets" && (
            <div className="pair">
              {INLETS.map((measure) => (
                <div key={measure}>
                  {amount(
                    measure,
                    m.charges.factor(m.measurement[measure].toLowerCase()),
                    (before?.method === method && before.weights.find((one) => one.measure === measure)?.factor) || "1",
                  )}
                </div>
              ))}
            </div>
          )}
        </>
      );
    case "area":
      return (
        <div className="pair">
          {amount("rate", m.charges.rate, before?.method === method ? before.rate : "")}
          <Pick
            name={named(method, "measure")}
            label={m.charges.measure}
            options={Object.fromEntries(AREAS.map((one) => [one, m.measurement[one]]))}
            defaultValue={before?.method === method ? before.measure : "carpet"}
          />
        </div>
      );
    case "quantity": {
      const old = before?.method === method ? before : undefined;
      return (
        <>
          <div className="pair">
            <Pick
              name={named(method, "counted")}
              label={m.charges.counted}
              options={m.charges.counteds}
              defaultValue={old?.counted ?? "parking_slots"}
            />
            {amount("fixed", m.charges.fixedPart, old?.fixed ?? "0")}
          </div>
          <fieldset className="part-amounts">
            <legend>{m.charges.steps}</legend>
            {Array.from({ length: steps }, (_, place) => (
              <div className="pair" key={place}>
                {steps > 1 && (
                  <Text
                    name={named(method, `bands.${place}.up_to`)}
                    label={m.charges.upTo(place + 1)}
                    {...(place === steps - 1 ? { help: m.charges.upToHelp } : { required: true })}
                    inputMode="decimal"
                    maxLength={20}
                    defaultValue={old?.bands[place]?.up_to ? plainPercent(old.bands[place].up_to) : ""}
                  />
                )}
                {amount(
                  `bands.${place}.rate`,
                  steps > 1 ? m.charges.rateOf(place + 1) : m.charges.rate,
                  old?.bands[place]?.rate ?? "",
                )}
              </div>
            ))}
            <div className="row-actions">
              {steps < 10 && <Button onClick={() => setSteps(steps + 1)}>{m.charges.addStep}</Button>}
              {steps > 1 && <Button onClick={() => setSteps(steps - 1)}>{m.charges.removeStep}</Button>}
            </div>
          </fieldset>
        </>
      );
    }
    case "percentage":
      return (
        <div className="pair">
          {amount("percent", m.charges.percent, before?.method === method ? before.percent : "")}
          <Pick
            name={named(method, "of_head_id")}
            label={m.charges.percentOf}
            options={{ "": m.charges.constructionCost, ...Object.fromEntries(others.map((one) => [one.id, one.name])) }}
            defaultValue={(before?.method === method && before.of_head_id) || ""}
          />
        </div>
      );
    case "listed":
      return (
        <Field label={m.charges.list} help={m.charges.listHelp}>
          {(field) => <textarea {...field} name={named(method, "amounts")} rows={8} required />}
        </Field>
      );
  }
}
