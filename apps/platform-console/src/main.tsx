import "@fontsource-variable/schibsted-grotesk";
import "./styles.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { connect, createQueryClient } from "./app/api";
import { App } from "./app/app";
import { StaffSession } from "./app/session";

async function start() {
  // Read at start and not built in, so that one build serves every environment.
  const config = (await (await fetch("/config.json")).json()) as { issuer: string; clientId: string };
  const session = new StaffSession(config);
  await session.resume();
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <App api={connect(session)} session={session} queries={createQueryClient()} />
    </StrictMode>,
  );
}

void start();
