import { result } from "@hsp/domain";
import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { everyPage, type Node, useApi, useMay, useSocietyId } from "../app/api";

export function useProfile() {
  const api = useApi();
  const society_id = useSocietyId();
  const enabled = useMay("society.profile.read");
  return useQuery({
    queryKey: [society_id, "profile"],
    queryFn: () => result(api.GET("/api/v1/societies/{society_id}/profile", { params: { path: { society_id } } })),
    enabled,
  });
}

export function useNodes() {
  const api = useApi();
  const society_id = useSocietyId();
  const enabled = useMay("society.structure.read");
  return useQuery({
    queryKey: [society_id, "structure", "nodes"],
    queryFn: async () =>
      (
        await result(
          api.GET("/api/v1/societies/{society_id}/structure-nodes", { params: { path: { society_id } } }),
        )
      ).items,
    enabled,
  });
}

/** Every flat of one building, for the picture of it. */
export function useUnits(node_id: string | undefined, enabled = true) {
  const api = useApi();
  const society_id = useSocietyId();
  return useQuery({
    queryKey: [society_id, "structure", "units", node_id ?? "all"],
    queryFn: () =>
      everyPage((cursor) =>
        result(
          api.GET("/api/v1/societies/{society_id}/units", {
            params: {
              path: { society_id },
              query: { limit: 100, ...(node_id ? { node_id } : {}), ...(cursor ? { cursor } : {}) },
            },
          }),
        ),
      ),
    enabled,
  });
}

/** Who lives in the flats of one building, by flat. */
export function useRegister(node_id: string) {
  const api = useApi();
  const society_id = useSocietyId();
  const enabled = useMay("property.register.read");
  return useQuery({
    queryKey: [society_id, "register", "node", node_id],
    queryFn: () =>
      everyPage((cursor) =>
        result(
          api.GET("/api/v1/societies/{society_id}/register", {
            params: { path: { society_id }, query: { node_id, limit: 100, ...(cursor ? { cursor } : {}) } },
          }),
        ),
      ),
    select: (rows) => new Map(rows.map((row) => [row.unit_id, row])),
    enabled,
  });
}

/** The flats of some people, by person. Tells two people of the same name apart. */
export function useFlatsOf(parties: { id: string }[]) {
  const api = useApi();
  const society_id = useSocietyId();
  const enabled = useMay("property.register.read");
  const ids = parties.map((party) => party.id);
  return useQuery({
    queryKey: [society_id, "register", "people", ids],
    queryFn: async () => {
      // One request takes 100 people.
      const parts = Array.from({ length: Math.ceil(ids.length / 100) }, (_, i) => ids.slice(i * 100, i * 100 + 100));
      const lists = await Promise.all(
        parts.map((party_id) =>
          result(
            api.GET("/api/v1/societies/{society_id}/party-flats", {
              params: { path: { society_id }, query: { party_id } },
            }),
          ),
        ),
      );
      return lists.flatMap((list) => list.items);
    },
    select: (flats) => Map.groupBy(flats, (flat) => flat.party_id),
    placeholderData: keepPreviousData,
    enabled: enabled && ids.length > 0,
  }).data;
}

/** Parents before what stands in them, each with its depth. */
export function asTree(nodes: Node[]): { node: Node; depth: number; units: number }[] {
  const inside = (parent: string | null): Node[] => nodes.filter((node) => node.parent_id === parent);
  const total = (node: Node): number =>
    node.unit_count + inside(node.id).reduce((sum, child) => sum + total(child), 0);
  const walk = (parent: string | null, depth: number): { node: Node; depth: number; units: number }[] =>
    inside(parent).flatMap((node) => [{ node, depth, units: total(node) }, ...walk(node.id, depth + 1)]);
  return walk(null, 0);
}

/** "Phase 1, Tower A", from the outside in. */
export function placeOf(nodes: Node[], nodeId: string | null): string {
  const names: string[] = [];
  for (let node = nodes.find((n) => n.id === nodeId); node; node = nodes.find((n) => n.id === node!.parent_id))
    names.unshift(node.name);
  return names.join(", ");
}
