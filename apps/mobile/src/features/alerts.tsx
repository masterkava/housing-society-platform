import type { Schemas } from "@hsp/api-client";
import { colours } from "@hsp/design-tokens";
import { S, useChange, useRead } from "@hsp/society-client";
import { Switch } from "react-native";

import { Card, Failure, Heading, Line, Quiet } from "../components/ui";
import { m } from "../i18n";

type Choice = Schemas["AlertChoice-Input"];

/** What rings on the phone. The server lists only what somebody may turn off. */
export function AlertChoices() {
  const query = useRead(["my-alert-choices"], (api, path) => api.GET(`${S}/my-alert-choices`, { params: { path } }));
  const save = useChange<unknown, Choice>((body) => (api, path) =>
    api.PUT(`${S}/my-alert-choices`, { params: { path }, body }),
  );
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  if (!query.data?.items.length) return null;
  return (
    <Card>
      <Heading>{m.alerts.title}</Heading>
      <Quiet>{m.alerts.help}</Quiet>
      <Failure error={save.error} />
      {query.data.items.map(({ category, push }, place) => {
        const name = m.alerts.of[category] ?? category;
        return (
          <Line
            key={category}
            first={place === 0}
            title={name}
            end={
              <Switch
                aria-label={name}
                accessibilityLabel={name}
                value={push}
                disabled={save.isPending}
                onValueChange={() => save.mutate({ category, push: !push })}
                trackColor={{ true: colours.good, false: "#8d847d" }}
                thumbColor="#fff"
              />
            }
          />
        );
      })}
    </Card>
  );
}
