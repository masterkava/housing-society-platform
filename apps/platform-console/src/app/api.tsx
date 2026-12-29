import { createPlatformApi, type PlatformApi, type PlatformSchemas } from "@hsp/api-client";
import { mayRetry, reachable, result } from "@hsp/domain";
import { QueryClient, useQuery } from "@tanstack/react-query";
import { createContext, type ReactNode, use } from "react";

import type { Session } from "./session";

export type Society = PlatformSchemas["SocietyView"];
export type Activity = PlatformSchemas["ActivityView"];
export function connect(session: Session, fetch?: (request: Request) => Promise<Response>) {
  const send = reachable(fetch ?? ((request) => globalThis.fetch(request)));
  return createPlatformApi({
    baseUrl: location.origin,
    getAccessToken: async () => session.token(),
    fetch: async (request) => {
      const response = await send(request);
      if (response.status === 401) session.expire();
      return response;
    },
  });
}

const Context = createContext<{ api: PlatformApi; session: Session } | null>(null);

export function AppContext(props: { api: PlatformApi; session: Session; children: ReactNode }) {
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
  new QueryClient({
    defaultOptions: {
      queries: {
        retry: mayRetry,
        staleTime: 10_000,
      },
    },
  });

export function useMe() {
  const api = useApi();
  return useQuery({ queryKey: ["me"], queryFn: () => result(api.GET("/platform/v1/me")) });
}

export type Permission =
  | "platform.society.create"
  | "platform.society.manage"
  | "platform.audit.read";

/** For showing and hiding. The server decides again on every request. */
export function useMay(permission: Permission): boolean {
  return useMe().data?.permissions.includes(permission) ?? false;
}
