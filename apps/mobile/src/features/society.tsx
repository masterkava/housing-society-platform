import { formatDay } from "@hsp/domain";
import { S, useRead, useSocietyId } from "@hsp/society-client";
import { useRouter } from "expo-router";

import { Badge, Card, Failure, Heading, Line, LinkLine, Loading, Quiet, Screen, Title, Words } from "../components/ui";
import { m } from "../i18n";
import { useUnreadNotices } from "./notices";
import { Top } from "./societies";

/** What the four tabs have no room for. */
const PAGES = ["notices", "complaints", "documents", "me"] as const;

export function Society() {
  const societyId = useSocietyId();
  const router = useRouter();
  const news = useUnreadNotices();
  const query = useRead(["committee"], (api, path) => api.GET(`${S}/committee`, { params: { path } }));
  const committee = query.data;
  return (
    <Screen>
      <Top />
      <Card>
        {PAGES.map((page, place) => {
          const { title, lead } = { ...m[page], ...(page === "me" && { title: m.me.open }) };
          const count = page === "notices" && news > 0 ? m.notices.count(news) : null;
          return (
            <LinkLine
              key={page}
              first={place === 0}
              label={count ? `${title}, ${count}` : title}
              title={title}
              below={lead}
              end={count ? <Badge tone="warn">{count}</Badge> : <Quiet>›</Quiet>}
              onPress={() => router.navigate({ pathname: `/s/[societyId]/${page}`, params: { societyId } })}
            />
          );
        })}
      </Card>
      <Title>{m.society.title}</Title>
      {query.isPending && <Loading />}
      <Failure error={query.error} retry={() => void query.refetch()} />
      {committee && committee.holders.length === 0 && (
        <Card>
          <Words>{m.society.none}</Words>
        </Card>
      )}
      {committee?.in_office_since && (
        <Quiet>
          {m.society.since(formatDay(committee.in_office_since))}
          {committee.planned_end && `, ${m.society.until(formatDay(committee.planned_end))}`}
        </Quiet>
      )}
      {(Object.keys(m.office) as (keyof typeof m.office)[]).map((office) => {
        const holders = committee?.holders.filter((one) => one.office === office) ?? [];
        return (
          holders.length > 0 && (
            <Card key={office}>
              <Heading>{m.office[office]}</Heading>
              {holders.map((one, place) => (
                <Line
                  key={one.display_name}
                  first={place === 0}
                  title={one.display_name}
                  below={one.kind === "acting" && one.until ? m.society.acting(formatDay(one.until)) : undefined}
                />
              ))}
            </Card>
          )
        );
      })}
    </Screen>
  );
}
