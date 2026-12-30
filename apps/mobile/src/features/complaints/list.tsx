import type { Schemas } from "@hsp/api-client";
import { colours } from "@hsp/design-tokens";
import { complaintState, formatInstant } from "@hsp/domain";
import { S, usePages, useSocietyId } from "@hsp/society-client";
import { useRouter } from "expo-router";
import { StyleSheet, Text, View } from "react-native";

import { Badge, Button, Card, Failure, Heading, LinkLine, Loading, Screen, Strong, Title, Words } from "../../components/ui";
import { m } from "../../i18n";
import { Back } from "../back";
import { type Home, useHomes } from "../homes";
import { SocietyName } from "../societies";


type Row = Schemas["ComplaintSummary"];

/** The homes for which this person may complain. The server says so with each home. */
export const useComplaintHomes = (): Home[] => {
  const all = useHomes().data?.items ?? [];
  const may = all.filter((home) => [...home.may_at_home, ...home.may_as_owner].includes("complaints.home.create"));
  return may.filter((home, place) => may.findIndex((other) => other.unit_id === home.unit_id) === place);
};

const useMine = () =>
  usePages(["complaints", "mine"], (cursor) => (api, path) =>
    api.GET(`${S}/my-complaints`, { params: { path, query: cursor ? { cursor } : {} } }),
  );
const useWork = () =>
  usePages(["complaints", "work"], (cursor) => (api, path) =>
    api.GET(`${S}/my-complaint-work`, { params: { path, query: cursor ? { cursor } : {} } }),
  );

const isOpen = (row: Row) => row.status !== "closed";

function useGo() {
  const router = useRouter();
  const societyId = useSocietyId();
  return {
    all: () => router.navigate({ pathname: "/s/[societyId]/complaints", params: { societyId } }),
    add: () => router.navigate({ pathname: "/s/[societyId]/complaints/new", params: { societyId } }),
    one: (complaintId: string) =>
      router.navigate({ pathname: "/s/[societyId]/complaints/[complaintId]", params: { societyId, complaintId } }),
  };
}

/** On the first screen: what is still open, and the way to a new one. A `worker` has no flat here,
 * so what they were given is all that this screen is for. */
export function ComplaintsCard({ worker }: { worker: boolean }) {
  const go = useGo();
  const mine = useMine();
  const work = useWork();
  const mayAdd = useComplaintHomes().length > 0;
  const open = mine.rows?.filter(isOpen) ?? [];
  const todo = work.rows ?? [];
  if (!mayAdd && !worker && !todo.length && !mine.rows?.length) return null;
  return (
    <>
      {(todo.length > 0 || (worker && work.rows)) && (
        <Card>
          <Heading>{m.complaints.forYou}</Heading>
          {todo.length === 0 && <Words>{m.complaints.nothingToDo}</Words>}
          <Rows rows={todo.slice(0, 3)} />
          {todo.length > 3 && <Button title={m.complaints.all} onPress={go.all} />}
        </Card>
      )}
      {(mayAdd || Boolean(mine.rows?.length)) && (
        <Card>
          <Heading>{m.complaints.title}</Heading>
          {open.length === 0 && <Words>{m.complaints.lead}</Words>}
          <Rows rows={open.slice(0, 3)} />
          {mayAdd && <Button title={m.complaints.add} onPress={go.add} />}
          {Boolean(mine.rows?.length) && <Button title={m.complaints.all} onPress={go.all} />}
        </Card>
      )}
    </>
  );
}

function Rows({ rows }: { rows: Row[] }) {
  const go = useGo();
  return rows.map((row, place) => (
    <LinkLine
      key={row.id}
      first={place === 0}
      label={m.complaints.open(row.title, row.unread)}
      title={
        <Strong>
          {row.unread && <Text style={s.dot}>● </Text>}
          {row.title}
        </Strong>
      }
      below={[placeOf(row), row.late && m.complaints.wasDue(formatInstant(row.due_at))].filter(Boolean).join("\n")}
      end={
        <View style={s.marks}>
          <State row={row} />
        </View>
      }
      onPress={() => go.one(row.id)}
    />
  ));
}

export const placeOf = (row: Row) =>
  [
    row.place === "home" ? row.unit_label : row.place === "building" ? row.building : m.complaintPlace.society,
    row.location,
  ]
    .filter(Boolean)
    .join(", ");

export function State({ row }: { row: Row }) {
  const { tone, text } = complaintState(row);
  return <Badge tone={tone}>{text}</Badge>;
}

export function Complaints() {
  const societyId = useSocietyId();
  const go = useGo();
  const mine = useMine();
  const work = useWork();
  const mayAdd = useComplaintHomes().length > 0;
  return (
    <Screen>
      <Back to="home" />
      <SocietyName societyId={societyId} />
      <Title>{m.complaints.title}</Title>
      {mayAdd && <Button look="main" title={m.complaints.add} onPress={go.add} />}
      <Failure error={mine.error ?? work.error} retry={() => void Promise.all([mine.refetch(), work.refetch()])} />
      {Boolean(work.rows?.length) && (
        <Card>
          <Heading>{m.complaints.forYou}</Heading>
          <Rows rows={work.rows ?? []} />
          {work.hasNextPage && (
            <Button title={m.complaints.more} busy={work.isFetchingNextPage} onPress={() => void work.fetchNextPage()} />
          )}
        </Card>
      )}
      {mine.isPending && <Loading />}
      {mine.rows && (mine.rows.length > 0 || mayAdd) && (
        <Card>
          <Heading>{m.complaints.yours}</Heading>
          {mine.rows.length === 0 && <Words>{m.complaints.noneYet}</Words>}
          <Rows rows={mine.rows} />
          {mine.hasNextPage && (
            <Button title={m.complaints.more} busy={mine.isFetchingNextPage} onPress={() => void mine.fetchNextPage()} />
          )}
        </Card>
      )}
      {mine.rows?.length === 0 && !mayAdd && work.rows?.length === 0 && (
        <Card>
          <Words>{m.complaints.none}</Words>
        </Card>
      )}
    </Screen>
  );
}

const s = StyleSheet.create({ marks: { alignItems: "flex-end", maxWidth: "45%" }, dot: { color: colours.brick } });
