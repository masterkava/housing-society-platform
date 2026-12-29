import { formatDay } from "@hsp/domain";
import { S, useRead, useSocietyId } from "@hsp/society-client";

import { Card, Failure, Heading, Line, Loading, Quiet, Screen, Title, Words } from "../components/ui";
import { m } from "../i18n";
import { SocietyName } from "./societies";

export function Society() {
  const societyId = useSocietyId();
  const query = useRead(["committee"], (api, path) => api.GET(`${S}/committee`, { params: { path } }));
  const committee = query.data;
  return (
    <Screen>
      <SocietyName societyId={societyId} />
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
