import { result } from "@hsp/domain";
import { useQuery } from "@tanstack/react-query";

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
