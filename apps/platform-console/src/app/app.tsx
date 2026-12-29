import { ApiError } from "@hsp/domain";
import { Button, Failure, Loading, UiWording } from "@hsp/ui-web";
import type { PlatformApi } from "@hsp/api-client";
import { type QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createRootRoute,
  createRoute,
  createRouter,
  Link,
  Outlet,
  type RouterHistory,
  RouterProvider,
} from "@tanstack/react-router";
import { useEffect, useState } from "react";

import { ActivityPage } from "../features/activity";
import { RegisterSocietyPage } from "../features/register-society";
import { SocietiesPage } from "../features/societies";
import { SocietyPage } from "../features/society";
import { m, words } from "../i18n";
import { AppContext, useMay, useMe, useSession } from "./api";
import { type Session, useSessionState } from "./session";
import { SignInPage } from "./sign-in";

function Frame() {
  const session = useSession();
  const me = useMe();
  const maySeeActivity = useMay("platform.audit.read");
  const refused = me.error instanceof ApiError && me.error.code === "platform.not_staff";
  return (
    <>
      <a href="#content" className="skip">
        {m.nav.skip}
      </a>
      <header>
        <Link to="/" className="brand">
          <img src="/icon.svg" alt="" width="28" height="28" />
          {m.product}
        </Link>
        {me.data && (
          <nav aria-label={m.nav.label}>
            <Link to="/">{m.nav.societies}</Link>
            {maySeeActivity && <Link to="/activity">{m.nav.activity}</Link>}
          </nav>
        )}
        <div className="who">
          {me.data && <span>{me.data.display_name}</span>}
          <Button onClick={() => void session.signOut()}>{m.signIn.out}</Button>
        </div>
      </header>
      <main id="content" tabIndex={-1}>
        {me.isPending && <Loading />}
        {refused && (
          <div className="empty">
            <h1>{m.signIn.notStaff}</h1>
            <p>{m.signIn.notStaffHelp}</p>
          </div>
        )}
        {me.isError && !refused && <Failure error={me.error} retry={() => void me.refetch()} />}
        {me.data && <Outlet />}
      </main>
    </>
  );
}

const root = createRootRoute({
  component: Frame,
  notFoundComponent: () => <Failure error={new ApiError({ code: "resource.not_found" })} />,
});
const societies = createRoute({ getParentRoute: () => root, path: "/", component: SocietiesPage });
const register = createRoute({
  getParentRoute: () => root,
  path: "/societies/new",
  component: RegisterSocietyPage,
});
const society = createRoute({
  getParentRoute: () => root,
  path: "/societies/$societyId",
  component: function One() {
    const { societyId } = society.useParams();
    return <SocietyPage key={societyId} societyId={societyId} />;
  },
});
const activity = createRoute({ getParentRoute: () => root, path: "/activity", component: ActivityPage });

const createAppRouter = (history?: RouterHistory) =>
  createRouter({
    routeTree: root.addChildren([societies, register, society, activity]),
    ...(history ? { history } : {}),
  });

declare module "@tanstack/react-router" {
  interface Register {
    router: ReturnType<typeof createAppRouter>;
  }
}

export function App(props: {
  api: PlatformApi;
  session: Session;
  queries: QueryClient;
  history?: RouterHistory;
}) {
  const [router] = useState(() => createAppRouter(props.history));
  const state = useSessionState(props.session);
  useEffect(() => {
    // Nothing that one person saw may be shown to the next.
    if (state !== "in") props.queries.clear();
  }, [state, props.queries]);
  return (
    <UiWording words={words}>
      {state !== "in" ? (
        <SignInPage session={props.session} state={state} />
      ) : (
        <AppContext api={props.api} session={props.session}>
          <QueryClientProvider client={props.queries}>
            <RouterProvider router={router} />
          </QueryClientProvider>
        </AppContext>
      )}
    </UiWording>
  );
}
