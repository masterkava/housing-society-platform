import "@hsp/ui-web/styles.css";
import "./styles.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { connect, createQueryClient, webSession } from "./app/api";
import { App } from "./app/app";

const session = webSession();
void session.resume();
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App api={connect(session, location.origin)} session={session} queries={createQueryClient()} />
  </StrictMode>,
);
