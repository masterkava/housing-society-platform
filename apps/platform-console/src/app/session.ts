import { InMemoryWebStorage, type User, UserManager, WebStorageStateStore } from "oidc-client-ts";
import { useSyncExternalStore } from "react";

export type SessionState = "in" | "out" | "expired" | "failed";

/** Who is signed in. The token stays in memory, so a reload asks the identity provider again. */
export interface Session {
  state(): SessionState;
  subscribe(listener: () => void): () => void;
  token(): string | null;
  signIn(): Promise<void>;
  signOut(): Promise<void>;
  expire(): void;
}

export const CALLBACK = "/signed-in";

export class StaffSession implements Session {
  private user: User | null = null;
  private current: SessionState = "out";
  private readonly listeners = new Set<() => void>();
  private readonly manager: UserManager;

  constructor(config: { issuer: string; clientId: string }) {
    this.manager = new UserManager({
      authority: config.issuer,
      client_id: config.clientId,
      redirect_uri: location.origin + CALLBACK,
      scope: "openid",
      userStore: new WebStorageStateStore({ store: new InMemoryWebStorage() }),
      // Holds only the state of a sign-in that is under way.
      stateStore: new WebStorageStateStore({ store: sessionStorage }),
      automaticSilentRenew: false,
    });
  }

  /** Finishes a sign-in when the identity provider has sent the person back. */
  async resume(): Promise<void> {
    if (location.pathname !== CALLBACK) return;
    let target = "/";
    try {
      this.user = await this.manager.signinRedirectCallback();
      this.current = "in";
      target = localPath(this.user.state);
    } catch {
      this.current = "failed";
    }
    history.replaceState(null, "", target);
  }

  state = () => this.current;

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  token(): string | null {
    return this.user && !this.user.expired ? (this.user.id_token ?? null) : null;
  }

  async signIn(): Promise<void> {
    try {
      await this.manager.signinRedirect({ state: location.pathname });
    } catch {
      this.become("failed");
    }
  }

  async signOut(): Promise<void> {
    this.user = null;
    this.become("out");
    await this.manager.removeUser();
  }

  expire(): void {
    this.user = null;
    this.become("expired");
  }

  private become(state: SessionState): void {
    this.current = state;
    for (const listener of this.listeners) listener();
  }
}

/** Only a path of this app, never another address. */
export function localPath(value: unknown): string {
  return typeof value === "string" && /^\/(?![/\\])/.test(value) ? value : "/";
}

export const useSessionState = (session: Session) =>
  useSyncExternalStore(session.subscribe, session.state);
