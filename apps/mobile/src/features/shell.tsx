import type { SocietyApi } from "@hsp/api-client";
import { type SessionState, type SocietySession, useFactorWanted } from "@hsp/society-client";
import { useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect } from "react";

import { Loading } from "../components/ui";
import { useView } from "../services/view";
import { SignIn } from "./sign-in";

/** Nothing behind it exists until somebody is signed in. */
export function Shell(props: {
  ready: boolean;
  api: SocietyApi;
  session: SocietySession;
  state: SessionState;
  children: ReactNode;
}) {
  const { session, state } = props;
  const queries = useQueryClient();
  // The sign-in is drawn again when somebody chooses another language there.
  useView();
  const factorWanted = useFactorWanted(session);
  useEffect(() => {
    // Nothing that one person saw may be shown to the next.
    if (state === "out" || state === "expired") queries.clear();
  }, [state, queries]);
  useEffect(() => {
    // No step in this app needs one so far. Whoever meets one is told, and does not wait forever.
    if (factorWanted) session.answerFactor(false);
  }, [factorWanted, session]);
  if (!props.ready || state === "starting") return <Loading />;
  if (state !== "in") return <SignIn api={props.api} session={session} state={state} />;
  return props.children;
}
