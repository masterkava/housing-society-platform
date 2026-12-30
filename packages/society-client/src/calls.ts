import type { SocietyApi } from "@hsp/api-client";
import { result } from "@hsp/domain";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useApi, useSocietyId } from "./api";

/** Every address inside a society starts with this. */
export const S = "/api/v1/societies/{society_id}";

type Answer<T> = Promise<{ data?: T; error?: unknown; response: Response }>;
export type Call<T> = (api: SocietyApi, path: { society_id: string }) => Answer<T>;

/** Reads something of the society in the address. `every` is for what changes while people look at
 * it, in milliseconds. */
export function useRead<T>(key: unknown[], read: Call<T>, enabled = true, every: number | false = false) {
  const api = useApi();
  const society_id = useSocietyId();
  return useQuery({
    ...(every ? { refetchInterval: every } : {}),
    queryKey: [society_id, ...key],
    queryFn: () => result(read(api, { society_id })),
    enabled,
    refetchInterval: every,
  });
}

/** Changes something, and reads again whatever is on screen. Registers depend on each other, so it
 * is safer to ask for everything than to guess what changed. */
export function useChange<T, V = void>(send: (value: V) => Call<T>, done?: (saved: T) => void) {
  const api = useApi();
  const society_id = useSocietyId();
  const queries = useQueryClient();
  return useMutation({
    mutationFn: (value: V) => result(send(value)(api, { society_id })),
    onSuccess: async (saved) => {
      await queries.invalidateQueries({ queryKey: [society_id] });
      done?.(saved);
    },
  });
}

/** Reads a long list page by page. `every` asks again after so many milliseconds. */
export function usePages<T>(
  key: unknown[],
  read: (cursor: string | undefined) => Call<{ items: T[]; next_cursor?: string | null }>,
  enabled = true,
  every?: number,
) {
  const api = useApi();
  const society_id = useSocietyId();
  const query = useInfiniteQuery({
    queryKey: [society_id, ...key],
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) => result(read(pageParam)(api, { society_id })),
    getNextPageParam: (page) => page.next_cursor ?? undefined,
    enabled,
    ...(every ? { refetchInterval: every } : {}),
  });
  return { ...query, rows: query.data?.pages.flatMap((page) => page.items) };
}
