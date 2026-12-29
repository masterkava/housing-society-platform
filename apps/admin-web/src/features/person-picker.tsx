import type { Schemas } from "@hsp/api-client";
import { fieldErrors } from "@hsp/domain";
import { Button, Failure, Field } from "@hsp/ui-web";
import { useDeferredValue, useState } from "react";

import { useMay } from "../app/api";
import { S, useChange, useRead } from "../app/calls";
import { useFormErrors } from "../app/form";
import { m } from "../i18n";
import { useFlatsOf } from "./queries";

export type Person = Pick<Schemas["PartySummary"], "id" | "display_name">;

/** Finds somebody in the register, or adds them on the spot. */
export function PersonPicker(props: {
  label: string;
  value: Person | null;
  choose: (person: Person | null) => void;
  /** The name of the field in the request, for what the server says about it. */
  name?: string;
}) {
  const errors = useFormErrors();
  const [text, setText] = useState("");
  const q = useDeferredValue(text.trim());
  const found = useRead(
    ["parties", "pick", q],
    (api, path) => api.GET(`${S}/parties`, { params: { path, query: { q, limit: 6 } } }),
    q.length > 0,
  );
  const flats = useFlatsOf(found.data?.items ?? []);
  const mayAdd = useMay("people.party.update");
  const [adding, setAdding] = useState(false);
  if (props.value)
    return (
      <div className="field picked">
        <span className="quiet">{props.label}</span>
        <strong>{props.value.display_name}</strong>
        <Button onClick={() => props.choose(null)}>{m.common.change}</Button>
      </div>
    );
  return (
    <div className="picker">
      <Field label={props.label} error={props.name && errors[props.name]}>
        {(field) => (
          <input
            {...field}
            type="search"
            autoComplete="off"
            placeholder={m.people.type}
            value={text}
            onChange={(event) => setText(event.target.value)}
          />
        )}
      </Field>
      {q && (
        <ul aria-label={m.people.found}>
          {found.data?.items.map((person) => (
            <li key={person.id}>
              <button type="button" onClick={() => props.choose(person)}>
                {person.display_name}{" "}
                <span className="quiet">
                  {flats
                    ?.get(person.id)
                    ?.map((flat) => flat.label)
                    .join(", ")}
                </span>
              </button>
            </li>
          ))}
          {mayAdd && found.data && !adding && (
            <li>
              <button type="button" className="new" onClick={() => setAdding(true)}>
                {m.people.addNew(text.trim())}
              </button>
            </li>
          )}
        </ul>
      )}
      {adding && q && <AddHere name={text.trim()} done={props.choose} />}
    </div>
  );
}

function AddHere({ name, done }: { name: string; done: (person: Person) => void }) {
  const [phone, setPhone] = useState("");
  const add = useChange<Schemas["PartyView"]>(
    () => (api, path) =>
      api.POST(`${S}/parties`, {
        params: { path },
        body: {
          kind: "person",
          display_name: name,
          contacts: phone.trim() ? [{ kind: "phone", value: phone }] : [],
        },
      }),
    done,
  );
  return (
    <div className="add-here">
      {add.isError && <Failure error={add.error} />}
      <Field label={m.people.phone} help={m.common.optional} error={fieldErrors(add.error)["contacts.0.value"]}>
        {(field) => (
          <input {...field} type="tel" autoFocus value={phone} onChange={(event) => setPhone(event.target.value)} />
        )}
      </Field>
      <Button busy={add.isPending} onClick={() => add.mutate()}>
        {m.people.addNew(name)}
      </Button>
    </div>
  );
}
