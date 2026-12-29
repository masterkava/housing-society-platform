import createClient, { type Client } from "openapi-fetch";

import type * as platform from "./generated/platform-api";
import type * as society from "./generated/society-api";

export type Schemas = society.components["schemas"];
export type PlatformSchemas = platform.components["schemas"];
export type Problem = Schemas["Problem"];
export type SocietyApi = Client<society.paths>;
export type PlatformApi = Client<platform.paths>;

export interface ApiOptions {
  baseUrl: string;
  /** Called for every request, so that a renewed token is used at once. */
  getAccessToken: () => Promise<string | null>;
  fetch?: (request: Request) => Promise<Response>;
}

function createApi<Paths extends {}>(options: ApiOptions): Client<Paths> {
  const client = createClient<Paths>({
    baseUrl: options.baseUrl,
    ...(options.fetch ? { fetch: options.fetch } : {}),
  });
  client.use({
    async onRequest({ request }) {
      const token = await options.getAccessToken();
      if (token) request.headers.set("Authorization", `Bearer ${token}`);
      return request;
    },
  });
  return client;
}

/** Client for `/api/v1`. Paths, parameters and results are typed from the committed contract. */
export const createSocietyApi = (options: ApiOptions): SocietyApi => createApi(options);

/** Client for `/platform/v1`, used only by the platform console. */
export const createPlatformApi = (options: ApiOptions): PlatformApi => createApi(options);
