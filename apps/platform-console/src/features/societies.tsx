import { formatDay, result, STATES } from "@hsp/domain";
import { Button, Failure, Loading } from "@hsp/ui-web";
import { useInfiniteQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { useApi, useMay } from "../app/api";
import { StatusBadge } from "../components/status-badge";
import { m } from "../i18n";

export function SocietiesPage() {
  const api = useApi();
  const mayRegister = useMay("platform.society.create");
  const query = useInfiniteQuery({
    queryKey: ["societies"],
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) =>
      result(
        api.GET("/platform/v1/societies", {
          params: { query: { limit: 20, ...(pageParam ? { cursor: pageParam } : {}) } },
        }),
      ),
    getNextPageParam: (page) => page.next_cursor ?? undefined,
  });
  const societies = query.data?.pages.flatMap((page) => page.items) ?? [];
  const register = mayRegister && (
    <Link to="/societies/new" className="button main">
      {m.societies.register}
    </Link>
  );
  return (
    <>
      <div className="page-head">
        <h1>{m.societies.title}</h1>
        {societies.length > 0 && register}
      </div>
      {query.isPending && <Loading />}
      {query.isError && <Failure error={query.error} retry={() => void query.refetch()} />}
      {query.isSuccess && societies.length === 0 && (
        <div className="empty">
          <h2>{m.societies.empty}</h2>
          {mayRegister && <p>{m.societies.emptyHelp}</p>}
          {register}
        </div>
      )}
      {societies.length > 0 && (
        <table>
          <thead>
            <tr>
              <th scope="col">{m.societies.name}</th>
              <th scope="col">{m.societies.type}</th>
              <th scope="col">{m.societies.state}</th>
              <th scope="col">{m.societies.created}</th>
              <th scope="col">{m.societies.status}</th>
            </tr>
          </thead>
          <tbody>
            {societies.map((society) => (
              <tr key={society.society_id}>
                <th scope="row">
                  <Link to="/societies/$societyId" params={{ societyId: society.society_id }}>
                    {society.name}
                  </Link>
                </th>
                <td data-label={m.societies.type}>{m.type[society.organisation_type]}</td>
                <td data-label={m.societies.state}>
                  {STATES[society.state_code] ?? society.state_code}
                </td>
                <td data-label={m.societies.created}>{formatDay(society.created_at)}</td>
                <td data-label={m.societies.status}>
                  <StatusBadge status={society.status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {query.hasNextPage && (
        <Button busy={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
    </>
  );
}
