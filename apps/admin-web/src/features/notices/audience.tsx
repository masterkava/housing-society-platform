import type { Schemas } from "@hsp/api-client";
import { Failure } from "@hsp/ui-web";
import { useState } from "react";

import { S, useRead } from "../../app/api";
import { useFormErrors } from "../../app/form";
import { m, words } from "../../i18n";
import { asTree, placeOf, useNodes } from "../queries";
import { type Flat, UnitPicker } from "../unit-picker";

export type Group = Schemas["Group"];
type Input = Schemas["AudienceInput"];
type Place = keyof typeof m.notices.place;

export interface Audience {
  groups: Group[];
  place: Place;
  nodes: string[];
  units: Flat[];
}

export const everyone: Audience = { groups: ["everyone"], place: "all", nodes: [], units: [] };

/** Only these belong to a flat. The server refuses a place for the others. */
const OF_A_FLAT: readonly Group[] = ["owners", "residents", "tenants"];
const placed = (groups: Group[]) => groups.length > 0 && groups.every((group) => OF_A_FLAT.includes(group));

export const audienceOf = (notice: Schemas["NoticeView"]): Audience => ({
  groups: notice.groups,
  place: notice.units.length > 0 ? "units" : notice.node_ids.length > 0 ? "nodes" : "all",
  nodes: notice.node_ids,
  units: notice.units,
});

/** What was chosen, without what no longer applies to it. */
export const asInput = ({ groups, place, nodes, units }: Audience): Input => ({
  groups,
  node_ids: placed(groups) && place === "nodes" ? nodes : [],
  unit_ids: placed(groups) && place === "units" ? units.map((unit) => unit.id) : [],
});

/** A place was asked for and none is chosen yet. It must not count as the whole society. */
export const unfinished = ({ groups, place, nodes, units }: Audience) =>
  groups.length === 0 ||
  (placed(groups) && ((place === "nodes" && nodes.length === 0) || (place === "units" && units.length === 0)));

/** How many people it would reach now. */
export function useCount(audience: Audience) {
  const body = asInput(audience);
  return useRead(
    ["notices", "count", body],
    (api, path) => api.POST(`${S}/notice-audiences`, { params: { path }, body }),
    !unfinished(audience),
  );
}

export function AudienceFields({ value, change }: { value: Audience; change: (value: Audience) => void }) {
  const errors = useFormErrors();
  const nodes = useNodes().data ?? [];
  // A society without buildings in its structure has only flats to choose from.
  const places = (Object.keys(m.notices.place) as Place[]).filter((place) => place !== "nodes" || nodes.length > 0);
  const [typed, setTyped] = useState(0);
  const has = (group: Group) => value.groups.includes(group);
  const toggle = (group: Group) => {
    if (has(group)) return change({ ...value, groups: value.groups.filter((one) => one !== group) });
    // Everyone includes the rest.
    const others = value.groups.filter((one) => one !== "everyone");
    change({ ...value, groups: group === "everyone" ? ["everyone"] : [...others, group] });
  };
  return (
    <>
      <fieldset className="stack-set">
        <legend>{m.notices.who}</legend>
        <div className="groups">
          {(Object.keys(m.notices.group) as Group[]).map((group) => (
            <label key={group} className={has(group) ? "group chosen" : "group"}>
              <input type="checkbox" checked={has(group)} onChange={() => toggle(group)} />
              <span>
                <strong>{m.notices.group[group]}</strong>
                <span className="quiet">{m.notices.groupHelp[group]}</span>
              </span>
            </label>
          ))}
        </div>
        {errors.audience && <p className="field-error">{words.fields[errors.audience] ?? words.fields.other}</p>}
      </fieldset>
      {placed(value.groups) && (
        <fieldset className="stack-set">
          <legend>{m.notices.where}</legend>
          <div className="wheres">
            {places.map((place) => (
              <label key={place} className="tick">
                <input
                  type="radio"
                  name="place"
                  checked={value.place === place}
                  onChange={() => change({ ...value, place })}
                />
                {m.notices.place[place]}
              </label>
            ))}
          </div>
          {value.place === "nodes" && (
            <div className="nodes">
              {asTree(nodes).map(({ node, depth }) => (
                <label key={node.id} className="tick" style={{ marginLeft: depth * 28 }}>
                  <input
                    type="checkbox"
                    checked={value.nodes.includes(node.id)}
                    onChange={() =>
                      change({
                        ...value,
                        nodes: value.nodes.includes(node.id)
                          ? value.nodes.filter((one) => one !== node.id)
                          : [...value.nodes, node.id],
                      })
                    }
                  />
                  {node.name}
                </label>
              ))}
            </div>
          )}
          {value.place === "units" && (
            <>
              {value.units.length > 0 && (
                <ul className="picks">
                  {value.units.map((unit) => (
                    <li key={unit.id}>
                      {unit.label}
                      <button
                        type="button"
                        aria-label={m.notices.unpick(unit.label)}
                        onClick={() => change({ ...value, units: value.units.filter((one) => one.id !== unit.id) })}
                      >
                        ×
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              <UnitPicker
                key={typed}
                name="unit_ids"
                value={null}
                choose={(unit) => {
                  if (unit && !value.units.some((one) => one.id === unit.id))
                    change({ ...value, units: [...value.units, { id: unit.id, label: unit.label }] });
                  setTyped(typed + 1);
                }}
              />
            </>
          )}
        </fieldset>
      )}
      <Reaches audience={value} />
    </>
  );
}

function Reaches({ audience }: { audience: Audience }) {
  const count = useCount(audience);
  if (count.isError) return <Failure error={count.error} retry={() => void count.refetch()} />;
  const found = unfinished(audience) ? undefined : count.data;
  return (
    <p className="reaches" role="status">
      {unfinished(audience) ? (
        m.notices.chooseFirst
      ) : !found ? (
        m.notices.counting
      ) : found.with_login + found.without_login === 0 ? (
        m.notices.nobody
      ) : (
        <>
          <strong>{m.notices.reaches(found.with_login)}</strong>{" "}
          {found.without_login > 0 && m.notices.noLogin(found.without_login)}
        </>
      )}
    </p>
  );
}

/** "Owners and tenants in Tower A". */
export function useAudienceName() {
  const nodes = useNodes().data ?? [];
  const list = new Intl.ListFormat("en-IN");
  return (notice: Schemas["NoticeView"]) => {
    const order = Object.keys(m.notices.group);
    const groups = [...notice.groups]
      .sort((a, b) => order.indexOf(a) - order.indexOf(b))
      .map((group, place) => (place === 0 ? m.notices.group[group] : m.notices.group[group].toLowerCase()));
    const places = [
      ...notice.node_ids.map((id) => placeOf(nodes, id)).filter(Boolean),
      ...notice.units.map((unit) => unit.label),
    ];
    return places.length > 0 ? m.notices.in(list.format(groups), list.format(places)) : list.format(groups);
  };
}

