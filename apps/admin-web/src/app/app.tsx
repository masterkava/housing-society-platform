import type { SocietyApi } from "@hsp/api-client";
import { ApiError } from "@hsp/domain";
import { Button, Failure, Loading, UiWording } from "@hsp/ui-web";
import { type QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createRootRoute,
  createRoute,
  createRouter,
  Link,
  Outlet,
  type RouterHistory,
  RouterProvider,
  useNavigate,
} from "@tanstack/react-router";
import { useEffect, useState } from "react";

import { BuildingsPage } from "../features/buildings";
import { FlatPage } from "../features/flat";
import { OverviewPage } from "../features/overview";
import { PeoplePage, PersonPage } from "../features/people";
import { SettingsPage } from "../features/settings";
import { SocietiesPage } from "../features/societies";
import { m, words } from "../i18n";
import { AppContext, useCapabilities, useMay, useMySocieties, useSession, useSocietyId } from "./api";
import { useSessionState, type WebSession } from "./session";
import { SecondFactor } from "./second-factor";
import { SignInPage } from "./sign-in";

function Frame() {
  const session = useSession();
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
        <SocietySwitcher />
        <div className="who">
          <Button onClick={() => void session.signOut()}>{m.signIn.out}</Button>
        </div>
      </header>
      <Outlet />
      <SecondFactor />
    </>
  );
}

function SocietySwitcher() {
  const societies = useMySocieties().data?.items ?? [];
  const navigate = useNavigate();
  const current = useSocietyId() as string | undefined;
  if (!current || !societies.some((society) => society.society_id === current)) return null;
  return (
    <select
      className="switcher"
      aria-label={m.nav.switch}
      value={current}
      onChange={(event) => {
        const societyId = event.target.value;
        void (societyId ? navigate({ to: "/s/$societyId", params: { societyId } }) : navigate({ to: "/" }));
      }}
    >
      {societies.map((society) => (
        <option key={society.society_id} value={society.society_id}>
          {society.name}
        </option>
      ))}
      <option value="">{m.nav.all}</option>
    </select>
  );
}

function SocietyFrame() {
  const societyId = useSocietyId();
  const capabilities = useCapabilities();
  const seesStructure = useMay("society.structure.read");
  const seesPeople = useMay("people.party.read");
  const seesProfile = useMay("society.profile.read");
  const params = { societyId };
  const refused = capabilities.error instanceof ApiError && capabilities.error.code === "resource.not_found";
  return (
    <div className="workspace">
      <nav aria-label={m.nav.label}>
        <Link to="/s/$societyId" params={params} activeOptions={{ exact: true }}>
          {m.nav.overview}
        </Link>
        {seesStructure && (
          <Link to="/s/$societyId/buildings" params={params}>
            {m.nav.buildings}
          </Link>
        )}
        {seesPeople && (
          <Link to="/s/$societyId/people" params={params}>
            {m.nav.people}
          </Link>
        )}
        {seesProfile && (
          <Link to="/s/$societyId/settings" params={params}>
            {m.nav.settings}
          </Link>
        )}
      </nav>
      <main id="content" tabIndex={-1}>
        {capabilities.isPending && <Loading />}
        {refused && (
          <div className="empty">
            <h1>{m.societies.unknown}</h1>
            <p>{m.societies.unknownHelp}</p>
          </div>
        )}
        {capabilities.isError && !refused && (
          <Failure error={capabilities.error} retry={() => void capabilities.refetch()} />
        )}
        {capabilities.data?.society_status === "suspended" && <p className="notice warn">{m.suspended}</p>}
        {capabilities.data && <Outlet />}
      </main>
    </div>
  );
}

const root = createRootRoute({
  component: Frame,
  notFoundComponent: () => (
    <main id="content">
      <Failure error={new ApiError({ code: "resource.not_found" })} />
    </main>
  ),
});
const home = createRoute({ getParentRoute: () => root, path: "/", component: SocietiesPage });
const society = createRoute({
  getParentRoute: () => root,
  path: "/s/$societyId",
  component: function OneSociety() {
    // Nothing on screen may survive a switch to another society.
    return <SocietyFrame key={society.useParams().societyId} />;
  },
});
const overview = createRoute({ getParentRoute: () => society, path: "/", component: OverviewPage });
const buildings = createRoute({
  getParentRoute: () => society,
  path: "/buildings",
  component: BuildingsPage,
  validateSearch: (search: Record<string, unknown>): { node?: string } =>
    typeof search.node === "string" ? { node: search.node } : {},
});
const flat = createRoute({
  getParentRoute: () => society,
  path: "/flats/$unitId",
  component: function OneFlat() {
    const { unitId } = flat.useParams();
    return <FlatPage key={unitId} unitId={unitId} />;
  },
});
const people = createRoute({ getParentRoute: () => society, path: "/people", component: PeoplePage });
const person = createRoute({
  getParentRoute: () => society,
  path: "/people/$partyId",
  component: function OnePerson() {
    const { partyId } = person.useParams();
    return <PersonPage key={partyId} partyId={partyId} />;
  },
});
const settings = createRoute({ getParentRoute: () => society, path: "/settings", component: SettingsPage });

const createAppRouter = (history?: RouterHistory) =>
  createRouter({
    routeTree: root.addChildren([home, society.addChildren([overview, buildings, flat, people, person, settings])]),
    ...(history ? { history } : {}),
  });

declare module "@tanstack/react-router" {
  interface Register {
    router: ReturnType<typeof createAppRouter>;
  }
}

export function App(props: {
  api: SocietyApi;
  session: WebSession;
  queries: QueryClient;
  history?: RouterHistory;
}) {
  const [router] = useState(() => createAppRouter(props.history));
  const state = useSessionState(props.session);
  useEffect(() => {
    // Nothing that one person saw may be shown to the next.
    if (state === "out" || state === "expired") props.queries.clear();
  }, [state, props.queries]);
  return (
    <UiWording words={words}>
      <QueryClientProvider client={props.queries}>
        {state === "starting" ? (
          <main>
            <Loading />
          </main>
        ) : state === "in" ? (
          <AppContext api={props.api} session={props.session}>
            <RouterProvider router={router} />
          </AppContext>
        ) : (
          <SignInPage api={props.api} session={props.session} state={state} />
        )}
      </QueryClientProvider>
    </UiWording>
  );
}
