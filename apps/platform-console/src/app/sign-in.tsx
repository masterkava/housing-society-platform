import { Buildings, Button } from "@hsp/ui-web";
import { useState } from "react";

import { m } from "../i18n";
import type { Session, SessionState } from "./session";

export function SignInPage({ session, state }: { session: Session; state: SessionState }) {
  const [busy, setBusy] = useState(false);
  return (
    <main className="sign-in">
      <div>
        <p className="brand">
          <img src="/icon.svg" alt="" width="36" height="36" />
          {m.product}
        </p>
        <h1>{m.signIn.title}</h1>
        <p className="lead">{m.signIn.intro}</p>
        {state === "expired" && (
          <p className="notice warn" role="status">
            {m.signIn.expired}
          </p>
        )}
        {state === "failed" && (
          <p className="notice bad" role="alert">
            {m.signIn.failed}
          </p>
        )}
        <Button
          look="main"
          busy={busy}
          onClick={() => {
            setBusy(true);
            void session.signIn().finally(() => setBusy(false));
          }}
        >
          {m.signIn.button}
        </Button>
      </div>
      <Buildings />
    </main>
  );
}
