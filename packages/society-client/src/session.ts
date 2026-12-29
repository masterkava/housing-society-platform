import type { Schemas } from "@hsp/api-client";
import { useSyncExternalStore } from "react";

export type SessionState = "starting" | "in" | "out" | "expired";
type Tokens = Schemas["SignedInView"];
type Send = (request: Request) => Promise<Response>;

/** Where a phone keeps the refresh token. */
export interface TokenStore {
  read(): Promise<string | null>;
  write(token: string | null): Promise<void>;
}

interface Options {
  /** Where the API answers, such as "https://society.example". */
  baseUrl: string;
  send?: Send;
  /** Only for an app. A browser has a cookie that no script can read. */
  store?: TokenStore;
  /** Lets one tab at a time renew, because each refresh token works once. */
  alone?: <T>(work: () => Promise<T>) => Promise<T>;
}

/** Who is signed in. The access token stays in memory. */
export class SocietySession {
  private access: { token: string; until: number } | null = null;
  private current: SessionState = "starting";
  private readonly listeners = new Set<() => void>();
  private waiting: ((confirmed: boolean) => void)[] = [];
  private renewal: Promise<string | null> | null = null;

  constructor(private readonly options: Options) {}

  state = () => this.current;

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  /** Continues an earlier session, if there is one. */
  async resume(): Promise<void> {
    await this.token();
    // A phone without a connection stays signed in. A browser cannot know whether it has a cookie.
    if (this.current === "starting") this.become(this.options.store ? "in" : "out");
  }

  /** The new refresh token is kept before anything else happens, because the old one is used up. */
  async accept(tokens: Tokens): Promise<void> {
    await this.options.store?.write(tokens.refresh_token);
    this.access = {
      token: tokens.access_token,
      until: Date.now() + (tokens.access_token_expires_in - 30) * 1000,
    };
    this.become("in");
  }

  /** Renews the token shortly before it ends. Several requests at once share one renewal. */
  token = async (): Promise<string | null> => {
    if (this.access && Date.now() < this.access.until) return this.access.token;
    if (this.current === "out" || this.current === "expired") return null;
    this.renewal ??= this.renew().finally(() => (this.renewal = null));
    return this.renewal;
  };

  private async renew(): Promise<string | null> {
    const kept = this.options.store ? await this.options.store.read().catch(() => null) : undefined;
    if (kept === null) {
      this.expire();
      return null;
    }
    const alone = this.options.alone ?? ((work) => work());
    const response = await alone(() => this.post("token-refreshes", kept)).catch(() => null);
    if (response?.ok) {
      await this.accept((await response.json()) as Tokens);
      return this.access!.token;
    }
    // Without an answer the session may still be good, so the next request tries again.
    if (response && response.status < 500) {
      await this.options.store?.write(null);
      this.expire();
    }
    return null;
  }

  async signOut(): Promise<void> {
    const kept = await this.options.store?.read().catch(() => null);
    await this.post("sign-outs", kept).catch(() => null);
    await this.options.store?.write(null);
    this.access = null;
    this.become("out");
  }

  expire(): void {
    this.access = null;
    this.become(this.current === "starting" ? "out" : "expired");
  }

  private post(path: string, refresh_token?: string | null): Promise<Response> {
    const send = this.options.send ?? ((request) => fetch(request));
    return send(
      new Request(`${this.options.baseUrl}/api/v1/auth/${path}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(refresh_token ? { refresh_token } : {}),
      }),
    );
  }

  /** Waits until the person has confirmed that it is them. False when they gave up. */
  secondFactor(): Promise<boolean> {
    return new Promise((answer) => {
      this.waiting = [...this.waiting, answer];
      this.tell();
    });
  }

  factorWanted = () => this.waiting.length > 0;

  answerFactor(confirmed: boolean): void {
    const waiting = this.waiting;
    this.waiting = [];
    this.tell();
    for (const answer of waiting) answer(confirmed);
  }

  private become(state: SessionState): void {
    this.current = state;
    this.tell();
  }

  private tell(): void {
    for (const listener of this.listeners) listener();
  }
}

export const useSessionState = (session: SocietySession) =>
  useSyncExternalStore(session.subscribe, session.state);

export const useFactorWanted = (session: SocietySession) =>
  useSyncExternalStore(session.subscribe, session.factorWanted);
