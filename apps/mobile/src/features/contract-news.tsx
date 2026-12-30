import type { Schemas } from "@hsp/api-client";
import { formatDay } from "@hsp/domain";
import { S, useChange, useMay, useRead } from "@hsp/society-client";

import { Button, Card, Failure, Heading, Strong, Words } from "../components/ui";
import { m } from "../i18n";

const EVERY = 5 * 60_000;
const SOURCE = "assets.maintenance_contract";

/** A maintenance contract ends soon. It stays on the first screen until they say that they have seen it. */
export function ContractNews() {
  const may = useMay("assets.contract.read");
  const news = useRead(
    ["my-notifications", "service"],
    (api, path) => api.GET(`${S}/my-notifications`, { params: { path, query: { category: "service", limit: 100 } } }),
    may,
    EVERY,
  ).data;
  if (!may) return null;
  return news?.items
    .filter((one) => one.source_type === SOURCE && !one.read_at)
    .map((one) => <News key={one.id} message={one} />);
}

/** Worded here from the contract, in the language of the phone. The message itself is in English. */
function News({ message }: { message: Schemas["NotificationView"] }) {
  const contract = useRead(["maintenance-contract", message.source_id], (api, path) =>
    api.GET(`${S}/maintenance-contracts/{contract_id}`, { params: { path: { ...path, contract_id: message.source_id } } }),
  );
  const read = useChange<unknown>(() => (api, path) =>
    api.POST(`${S}/my-notifications/{notification_id}/read`, { params: { path: { ...path, notification_id: message.id } } }),
  );
  if (contract.isPending) return null;
  const { data } = contract;
  return (
    <Card>
      <Heading>{m.contractNews.title}</Heading>
      <Strong>{data ? m.contractNews.ends(formatDay(data.ends_on)) : message.title}</Strong>
      <Words>{data ? m.contractNews.what(data.covers, data.company_name) : message.body}</Words>
      <Failure error={read.error} />
      <Button title={m.contractNews.seen} busy={read.isPending} onPress={() => read.mutate()} />
    </Card>
  );
}
