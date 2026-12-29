import { formatInstant, result } from "@hsp/domain";
import { Button, Failure, Loading } from "@hsp/ui-web";
import { useInfiniteQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { type Activity, useApi } from "../app/api";
import { m } from "../i18n";

function what(entry: Activity): string {
  const status = entry.changes.status?.new;
  if (status && status in m.status) return m.activity.to(m.status[status as keyof typeof m.status]);
  return m.activity.actions[entry.action] ?? entry.action;
}

/** For the whole platform, or for one society. */
export function ActivityList({ societyId }: { societyId?: string }) {
  const api = useApi();
  const query = useInfiniteQuery({
    queryKey: ["activity", societyId ?? "all"],
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) =>
      result(
        api.GET("/platform/v1/activity", {
          params: {
            query: {
              limit: 20,
              ...(societyId ? { society_id: societyId } : {}),
              ...(pageParam ? { cursor: pageParam } : {}),
            },
          },
        }),
      ),
    getNextPageParam: (page) => page.next_cursor ?? undefined,
  });
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const entries = query.data.pages.flatMap((page) => page.items);
  if (entries.length === 0) return <p className="quiet">{m.activity.empty}</p>;
  return (
    <>
      <ol className="activity">
        {entries.map((entry) => (
          <li key={entry.id}>
            <div>
              <strong>{what(entry)}</strong>
              {!societyId && entry.society_name && (
                <Link to="/societies/$societyId" params={{ societyId: entry.object_id }}>
                  {entry.society_name}
                </Link>
              )}
            </div>
            {entry.reason && <p>{entry.reason}</p>}
            <p className="quiet">
              {entry.staff_name}, <time dateTime={entry.occurred_at}>{formatInstant(entry.occurred_at)}</time>
            </p>
          </li>
        ))}
      </ol>
      {query.hasNextPage && (
        <Button busy={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
    </>
  );
}

export function ActivityPage() {
  return (
    <>
      <h1>{m.activity.title}</h1>
      <p className="lead">{m.activity.intro}</p>
      <ActivityList />
    </>
  );
}
