import "@hsp/ui-web/styles.css";
import "./styles.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { connect, createQueryClient } from "./app/api";
import { App } from "./app/app";
import { WebSession } from "./app/session";

const session = new WebSession();
void session.resume();
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App api={connect(session)} session={session} queries={createQueryClient()} />
  </StrictMode>,
);
