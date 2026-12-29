import type { Schemas } from "@hsp/api-client";
import { useSyncExternalStore } from "react";

export type SessionState = "starting" | "in" | "out" | "expired";
type Tokens = Schemas["SignedInView"];
type Send = (request: Request) => Promise<Response>;

/**
 * Who is signed in. The access token stays in memory. The refresh token is in a cookie that no
 * script can read, so a reload continues the session without storing anything here.
 */
export class WebSession {
  private access: { token: string; until: number } | null = null;
  private current: SessionState = "starting";
  private readonly listeners = new Set<() => void>();
  private waiting: ((confirmed: boolean) => void)[] = [];
  private renewal: Promise<string | null> | null = null;

  constructor(private readonly send: Send = (request) => fetch(request)) {}

  state = () => this.current;

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  /** Continues an earlier session, if there is one. */
  async resume(): Promise<void> {
    await this.token();
    if (this.current === "starting") this.become("out");
  }

  accept(tokens: Tokens): void {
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
    // One tab at a time, because each refresh token works once.
    const locked = navigator.locks
      ? <T>(work: () => Promise<T>) => navigator.locks.request("hsp-refresh", work)
      : <T>(work: () => Promise<T>) => work();
    const response = await locked(() => this.post("token-refreshes")).catch(() => null);
    if (response?.ok) {
      this.accept((await response.json()) as Tokens);
      return this.access!.token;
    }
    // Without an answer the session may still be good, so the next request tries again.
    if (response && response.status < 500) this.expire();
    return null;
  }

  async signOut(): Promise<void> {
    await this.post("sign-outs").catch(() => null);
    this.access = null;
    this.become("out");
  }

  expire(): void {
    this.access = null;
    this.become(this.current === "starting" ? "out" : "expired");
  }

  private post(path: string): Promise<Response> {
    return this.send(
      new Request(new URL(`/api/v1/auth/${path}`, location.origin), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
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

export const useSessionState = (session: WebSession) =>
  useSyncExternalStore(session.subscribe, session.state);

export const useFactorWanted = (session: WebSession) =>
  useSyncExternalStore(session.subscribe, session.factorWanted);
