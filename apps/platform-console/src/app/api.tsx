import { createPlatformApi, type PlatformApi, type PlatformSchemas } from "@hsp/api-client";
import { QueryClient, useQuery } from "@tanstack/react-query";
import { createContext, type ReactNode, use } from "react";

import { m } from "../i18n";
import type { Session } from "./session";

export type Society = PlatformSchemas["SocietyView"];
export type Activity = PlatformSchemas["ActivityView"];
type Problem = PlatformSchemas["Problem"];

export class ApiError extends Error {
  readonly code: string;
  readonly requestId: string | undefined;
  /** Message for each field, by its name in the request body. */
  readonly fields: Record<string, string>;

  constructor(problem?: Partial<Problem>) {
    const code = problem?.code ?? "unknown";
    super(m.errors[code] ?? m.errors.unknown);
    this.code = code;
    this.requestId = problem?.request_id;
    this.fields = Object.fromEntries(
      (problem?.errors ?? []).map((error) => [
        error.field.replace(/^body\./, ""),
        m.fields[error.code] ?? m.fields.other!,
      ]),
    );
  }
}

export function connect(session: Session, fetch?: (request: Request) => Promise<Response>) {
  const send = fetch ?? ((request: Request) => globalThis.fetch(request));
  return createPlatformApi({
    baseUrl: location.origin,
    getAccessToken: async () => session.token(),
    fetch: async (request) => {
      const response = await send(request).catch(() => {
        throw new ApiError({ code: "offline" });
      });
      if (response.status === 401) session.expire();
      return response;
    },
  });
}

/** Turns a refusal into an exception, which is what the query library expects. */
export async function result<T>(call: Promise<{ data?: T; error?: unknown }>): Promise<T> {
  const { data, error } = await call;
  if (data === undefined) throw new ApiError((error ?? {}) as Partial<Problem>);
  return data;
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
        // A refusal will not change by asking again. A lost connection may.
        retry: (count, error) =>
          count < 2 && error instanceof ApiError && ["offline", "service.unavailable"].includes(error.code),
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
