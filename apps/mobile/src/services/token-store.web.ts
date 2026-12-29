import type { TokenStore } from "@hsp/society-client";

let kept: string | null = null;

/** Only for looking at the app in a browser during development. A reload signs out. */
export const tokenStore: TokenStore = {
  read: async () => kept,
  write: async (token) => {
    kept = token;
  },
};
