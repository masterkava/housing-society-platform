import type { Schemas } from "@hsp/api-client";
import { S, useRead } from "@hsp/society-client";

import { m } from "../i18n";

export type Home = Schemas["HomeView"];

export function useHomes() {
  return useRead(["homes"], (api, path) => api.GET(`${S}/homes`, { params: { path } }));
}

/** Everybody but the first person, who needs no relationship to themselves. */
export type Other = Exclude<keyof typeof m.relationship, "primary">;
export function others(): Record<Other, string> {
  const { primary: _primary, ...rest } = m.relationship;
  return rest;
}
