import { SocietySession } from "@hsp/society-client";

export * from "@hsp/society-client";

type Send = (request: Request) => Promise<Response>;

/** The refresh token is in a cookie that no script can read, so a reload continues the session. */
export const webSession = (send?: Send) =>
  new SocietySession({
    baseUrl: location.origin,
    ...(send ? { send } : {}),
    ...(navigator.locks ? { alone: async (work) => navigator.locks.request("hsp-refresh", work) } : {}),
  });
