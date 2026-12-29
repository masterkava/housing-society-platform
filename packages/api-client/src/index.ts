import createClient, { type Client } from "openapi-fetch";

import type { components, paths } from "./generated/society-api";

export type Schemas = components["schemas"];
export type Problem = Schemas["Problem"];
export type SocietyApi = Client<paths>;

export interface SocietyApiOptions {
  baseUrl: string;
  /** Called for every request, so that a renewed token is used at once. */
  getAccessToken: () => Promise<string | null>;
  fetch?: (request: Request) => Promise<Response>;
}

/** Client for `/api/v1`. Paths, parameters and results are typed from the committed contract. */
export function createSocietyApi(options: SocietyApiOptions): SocietyApi {
  const client = createClient<paths>({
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
