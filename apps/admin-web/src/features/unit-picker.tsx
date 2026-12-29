import type { Schemas } from "@hsp/api-client";
import { Button, Field } from "@hsp/ui-web";
import { useDeferredValue, useState } from "react";

import type { Unit } from "../app/api";
import { S, useRead } from "../app/calls";
import { useFormErrors } from "../app/form";
import { m } from "../i18n";

export type Flat = Pick<Schemas["UnitView"], "id" | "label">;

/** Finds a flat by its number. */
export function UnitPicker(props: {
  value: Flat | null;
  choose: (flat: Flat | null) => void;
  /** The name of the field in the request, for what the server says about it. */
  name: string;
}) {
  const errors = useFormErrors();
  const [text, setText] = useState("");
  const q = useDeferredValue(text.trim());
  const found = useRead<{ items: Unit[] }>(
    ["structure", "pick", q],
    (api, path) => api.GET(`${S}/units`, { params: { path, query: { q, limit: 6 } } }),
    q.length > 0,
  );
  if (props.value)
    return (
      <div className="field picked">
        <span className="quiet">{m.unitPicker.flat}</span>
        <strong>{props.value.label}</strong>
        <Button onClick={() => props.choose(null)}>{m.common.change}</Button>
      </div>
    );
  return (
    <div className="picker">
      <Field label={m.unitPicker.flat} error={errors[props.name]}>
        {(field) => (
          <input
            {...field}
            type="search"
            autoComplete="off"
            autoFocus
            placeholder={m.unitPicker.type}
            value={text}
            onChange={(event) => setText(event.target.value)}
          />
        )}
      </Field>
      {q && found.data && (
        <ul aria-label={m.unitPicker.found}>
          {found.data.items.map((unit) => (
            <li key={unit.id}>
              <button type="button" onClick={() => props.choose(unit)}>
                {unit.label}
              </button>
            </li>
          ))}
          {found.data.items.length === 0 && <li className="quiet none">{m.unitPicker.none}</li>}
        </ul>
      )}
    </div>
  );
}
