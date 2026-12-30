import type { Schemas } from "@hsp/api-client";
import { fileFacts, formatDay } from "@hsp/domain";
import { S, useApi, usePages, useSocietyId } from "@hsp/society-client";
import { useMutation } from "@tanstack/react-query";
import { useDeferredValue, useState } from "react";

import { Button, Card, Failure, Field, Heading, LinkLine, Loading, Quiet, Screen, Title, Words } from "../components/ui";
import { m } from "../i18n";
import { openPaper } from "../services/open-paper";
import { Back } from "./back";
import { SocietyName } from "./societies";

type Row = Schemas["DocumentSummary"];

const GROUPS = Object.keys(m.documents.groups) as Row["category"][];

/** Everything that this person may read. The server has chosen it already. */
export function Documents() {
  const api = useApi();
  const society_id = useSocietyId();
  const [text, setText] = useState("");
  const q = useDeferredValue(text.trim());
  const list = usePages(["my-documents", q], (cursor) => (client, path) =>
    client.GET(`${S}/my-documents`, {
      params: { path, query: { limit: 100, ...(q ? { q } : {}), ...(cursor ? { cursor } : {}) } },
    }),
  );
  const show = useMutation({ mutationFn: (row: Row) => openPaper(api, { society_id }, row) });
  const rows = list.rows;
  return (
    <Screen>
      <Back to="society" />
      <SocietyName societyId={society_id} />
      <Title>{m.documents.title}</Title>
      {(q || (rows && rows.length > 0)) && (
        <Field label={m.documents.search} value={text} onChangeText={setText} autoCorrect={false} />
      )}
      {list.isPending && <Loading />}
      <Failure error={list.error} retry={() => void list.refetch()} />
      <Failure error={show.error} />
      {rows?.length === 0 && (
        <Card>
          <Words>{q ? m.documents.nothing : m.documents.none}</Words>
        </Card>
      )}
      {GROUPS.map((group) => {
        const inside = rows?.filter((row) => row.category === group) ?? [];
        return (
          inside.length > 0 && (
            <Card key={group}>
              <Heading>{m.documents.groups[group]}</Heading>
              {inside.map((row, place) => (
                <LinkLine
                  key={row.id}
                  first={place === 0}
                  label={m.documents.open(row.title)}
                  title={row.title}
                  below={[
                    [row.unit_label, row.dated_on && formatDay(row.dated_on), fileFacts(row)].filter(Boolean).join(" · "),
                    row.note,
                  ]
                    .filter(Boolean)
                    .join("\n")}
                  end={show.isPending && show.variables.id === row.id ? <Quiet>{m.documents.opening}</Quiet> : null}
                  onPress={() => !show.isPending && show.mutate(row)}
                />
              ))}
            </Card>
          )
        );
      })}
      {list.hasNextPage && (
        <Button title={m.documents.more} busy={list.isFetchingNextPage} onPress={() => void list.fetchNextPage()} />
      )}
    </Screen>
  );
}
