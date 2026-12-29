import { useState } from "react";

import { Button } from "../components/ui";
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

/** Three blocks of flats. Decoration only. */
function Buildings() {
  const windows = (x: number, y: number, columns: number, rows: number, lit: number) =>
    Array.from({ length: columns * rows }, (_, i) => (
      <rect
        key={`${x}-${i}`}
        x={x + (i % columns) * 34}
        y={y + Math.floor(i / columns) * 46}
        width="18"
        height="26"
        fill={(i * 7 + lit) % 5 === 0 ? "#ffd9a0" : "#5e1a0c"}
      />
    ));
  return (
    <svg className="buildings" viewBox="0 0 640 800" preserveAspectRatio="xMidYMax slice" aria-hidden="true">
      <rect width="640" height="800" fill="#f0b48c" />
      <circle cx="470" cy="190" r="74" fill="#fbe3c0" />
      <path d="M0 800V430h110v-60h120v430zM430 800V350h210v450z" fill="#d98a63" />
      <path d="M300 800V250l170-50v600z" fill="#8c2712" />
      <path d="M470 200l70 30v570h-70z" fill="#6f1d0c" />
      {windows(322, 290, 4, 10, 2)}
      <path d="M70 800V440h190v360z" fill="#b23a1e" />
      <path d="M260 440l50 24v336h-50z" fill="#8c2712" />
      {windows(92, 470, 5, 7, 4)}
      <path d="M0 770h640v30H0z" fill="#3d1208" />
    </svg>
  );
}
