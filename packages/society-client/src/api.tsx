import { createSocietyApi, type Schemas, type SocietyApi } from "@hsp/api-client";
import { mayRetry, reachable, result } from "@hsp/domain";
import { QueryClient, useQuery } from "@tanstack/react-query";
import { createContext, type ReactNode, use } from "react";

import type { SocietySession } from "./session";

type Send = (request: Request) => Promise<Response>;

export function connect(session: SocietySession, baseUrl: string, fetch?: Send): SocietyApi {
  const send = reachable(fetch ?? ((request) => globalThis.fetch(request)));
  return createSocietyApi({
    baseUrl,
    getAccessToken: session.token,
    fetch: async (request) => {
      const again = request.clone();
      const response = await send(request);
      if (response.status === 401 && !request.url.includes("/api/v1/auth/")) {
        const problem = (await response.clone().json().catch(() => null)) as { code?: string } | null;
        if (problem?.code === "auth.not_signed_in") session.expire();
        if (problem?.code === "auth.step_up_needed" && (await session.secondFactor())) return send(again);
      }
      return response;
    },
  });
}

const Context = createContext<{ api: SocietyApi; session: SocietySession } | null>(null);

export function AppContext(props: { api: SocietyApi; session: SocietySession; children: ReactNode }) {
  return <Context value={{ api: props.api, session: props.session }}>{props.children}</Context>;
}

function useApp() {
  const value = use(Context);
  if (!value) throw new Error("AppContext is missing");
  return value;
}

export const useApi = () => useApp().api;
export const useSession = () => useApp().session;

export const createQueryClient = () =>
  new QueryClient({ defaultOptions: { queries: { retry: mayRetry, staleTime: 10_000 } } });

const Society = createContext<string | null>(null);

/** Everything inside it belongs to one society. Give it a `key`, so that nothing survives a switch. */
export function SocietyScope({ societyId, children }: { societyId: string; children: ReactNode }) {
  return <Society value={societyId}>{children}</Society>;
}

export function useSocietyId(): string {
  const societyId = use(Society);
  if (!societyId) throw new Error("SocietyScope is missing");
  return societyId;
}

export function useMySocieties() {
  const api = useApi();
  return useQuery({
    queryKey: ["my-societies"],
    queryFn: () => result(api.GET("/api/v1/me/societies")),
  });
}

export function useCapabilities() {
  const api = useApi();
  const society_id = useSocietyId();
  return useQuery({
    queryKey: [society_id, "capabilities"],
    queryFn: () =>
      result(api.GET("/api/v1/societies/{society_id}/capabilities", { params: { path: { society_id } } })),
  });
}

/** For showing and hiding. The server decides again on every request. */
export function useMay(permission: string): boolean {
  return useCapabilities().data?.permissions.includes(permission) ?? false;
}

/** For the pages of somebody who was appointed for one building only, too. */
export function useMayAnywhere(permission: string): boolean {
  const known = useCapabilities().data;
  return Boolean(known && [...known.permissions, ...(known.in_buildings ?? [])].includes(permission));
}

/** Walks through every page of a list that is known to be short enough to show at once. */
export async function everyPage<T>(
  load: (cursor: string | undefined) => Promise<{ items: T[]; next_cursor: string | null }>,
): Promise<T[]> {
  const items: T[] = [];
  let cursor: string | undefined;
  do {
    const page = await load(cursor);
    items.push(...page.items);
    cursor = page.next_cursor ?? undefined;
  } while (cursor);
  return items;
}

export type Node = Schemas["ListedNode"];
export type Unit = Schemas["UnitView"];
