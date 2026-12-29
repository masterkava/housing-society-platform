import { createSocietyApi, type Schemas, type SocietyApi } from "@hsp/api-client";
import { mayRetry, reachable, result } from "@hsp/domain";
import { QueryClient, useQuery } from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";
import { createContext, type ReactNode, use } from "react";

import type { WebSession } from "./session";

type Send = (request: Request) => Promise<Response>;

export function connect(session: WebSession, fetch?: Send): SocietyApi {
  const send = reachable(fetch ?? ((request) => globalThis.fetch(request)));
  return createSocietyApi({
    baseUrl: location.origin,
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

const Context = createContext<{ api: SocietyApi; session: WebSession } | null>(null);

export function AppContext(props: { api: SocietyApi; session: WebSession; children: ReactNode }) {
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

/** The society in the address. Every page inside a society has one. */
export const useSocietyId = () => useParams({ strict: false }).societyId!;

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
