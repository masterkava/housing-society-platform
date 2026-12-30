import type { Schemas } from "@hsp/api-client";
import { colours, radius } from "@hsp/design-tokens";
import { formatDay, formatInstant } from "@hsp/domain";
import { S, useChange, usePages, useRead, useSocietyId } from "@hsp/society-client";
import { useRouter } from "expo-router";
import { useEffect } from "react";
import { Pressable, StyleSheet, View } from "react-native";

import { Button, Card, Failure, FONT, Heading, Loading, Quiet, Screen, Strong, Text, Title, Words } from "../components/ui";
import { m } from "../i18n";
import { Back } from "./back";
import { SocietyName } from "./societies";

type Notice = Schemas["MyNoticeView"];

/** Asked again every minute, because an emergency must not wait until somebody touches the screen. */
const useNotices = () =>
  usePages(
    ["my-notices"],
    (cursor) => (api, path) => api.GET(`${S}/my-notices`, { params: { path, query: cursor ? { cursor } : {} } }),
    true,
    60_000,
  );

export const useUnreadNotices = () => useNotices().rows?.filter((one) => one.unread).length ?? 0;

function useOpen() {
  const router = useRouter();
  const societyId = useSocietyId();
  return (noticeId: string) =>
    router.navigate({ pathname: "/s/[societyId]/notices/[noticeId]", params: { societyId, noticeId } });
}

export function Notices() {
  const societyId = useSocietyId();
  const list = useNotices();
  const rows = list.rows ?? [];
  const parts = [
    { name: m.notices.now, rows: rows.filter((one) => one.current) },
    { name: m.notices.earlier, rows: rows.filter((one) => !one.current) },
  ].filter((part) => part.rows.length > 0);
  return (
    <Screen>
      <Back to="society" />
      <SocietyName societyId={societyId} />
      <Title>{m.notices.title}</Title>
      {list.isPending && <Loading />}
      <Failure error={list.error} retry={() => void list.refetch()} />
      {list.rows?.length === 0 && (
        <Card>
          <Heading>{m.notices.none}</Heading>
          <Words>{m.notices.noneHelp}</Words>
        </Card>
      )}
      {parts.map((part) => (
        <View key={part.name} style={s.part}>
          {parts.length > 1 && <Heading>{part.name}</Heading>}
          {part.rows.map((one) => (
            <Row key={one.id} notice={one} />
          ))}
        </View>
      ))}
      {list.hasNextPage && (
        <Button title={m.notices.more} busy={list.isFetchingNextPage} onPress={() => void list.fetchNextPage()} />
      )}
    </Screen>
  );
}

const EDGE: Record<Notice["kind"], string> = {
  general: colours.line,
  service: colours.warn,
  meeting: colours.blue,
  event: colours.blue,
  emergency: colours.bad,
};

function Row({ notice }: { notice: Notice }) {
  const open = useOpen();
  return (
    <Pressable
      role="link"
      aria-label={m.notices.open(notice.title, notice.unread)}
      onPress={() => open(notice.id)}
      style={({ pressed }) => [s.row, { borderLeftColor: EDGE[notice.kind] }, pressed && s.pressed]}
    >
      <View style={s.top}>
        <Text style={[s.kind, notice.kind === "emergency" && s.bad]}>{m.noticeKind[notice.kind]}</Text>
        {notice.unread && <Text style={s.new}>{m.notices.unread}</Text>}
      </View>
      <Strong>{notice.title}</Strong>
      <Text numberOfLines={2} style={s.start}>
        {notice.body.replace(/\s+/g, " ")}
      </Text>
      <Quiet>{formatInstant(notice.sent_at)}</Quiet>
    </Pressable>
  );
}

const FEW = 2;

/** On the first screen, until somebody has read them. */
export function NewNotices() {
  const router = useRouter();
  const societyId = useSocietyId();
  const rows = useNotices().rows?.filter((one) => one.kind !== "emergency" && one.current && one.unread) ?? [];
  if (rows.length === 0) return null;
  return (
    <View style={s.part}>
      <Heading>{m.notices.title}</Heading>
      {rows.slice(0, FEW).map((one) => (
        <Row key={one.id} notice={one} />
      ))}
      {rows.length > FEW && (
        <Button
          title={m.notices.all}
          onPress={() => router.navigate({ pathname: "/s/[societyId]/notices", params: { societyId } })}
        />
      )}
    </View>
  );
}

/** Above everything else on the first screen, until somebody has read it. */
export function Emergencies() {
  const open = useOpen();
  const rows = useNotices().rows?.filter((one) => one.kind === "emergency" && one.current && one.unread) ?? [];
  return rows.map((one) => (
    <Pressable
      key={one.id}
      role="link"
      aria-label={`${m.noticeKind.emergency}: ${one.title}`}
      onPress={() => open(one.id)}
      style={({ pressed }) => [s.alarm, pressed && s.pressed]}
    >
      <Text style={s.alarmKind}>{m.noticeKind.emergency}</Text>
      <Text style={s.alarmTitle}>{one.title}</Text>
      <Text style={s.alarmLook}>{m.notices.look}</Text>
    </Pressable>
  ));
}

export function OneNotice({ noticeId }: { noticeId: string }) {
  const query = useRead(["my-notice", noticeId], (api, path) =>
    api.GET(`${S}/my-notices/{notice_id}`, { params: { path: { ...path, notice_id: noticeId } } }),
  );
  const { mutate: read } = useChange<unknown, string>((notice_id) => (api, path) =>
    api.POST(`${S}/my-notices/{notice_id}/read`, { params: { path: { ...path, notice_id } } }),
  );
  const notice = query.data;
  const unread = notice?.unread ?? false;
  useEffect(() => {
    if (unread) read(noticeId);
  }, [unread, noticeId, read]);
  return (
    <Screen>
      <Back to="notices" />
      {query.isPending && <Loading />}
      <Failure error={query.error} retry={() => void query.refetch()} />
      {notice && (
        <View style={[s.sheet, { borderTopColor: EDGE[notice.kind] }]}>
          <Text style={[s.kind, notice.kind === "emergency" && s.bad]}>{m.noticeKind[notice.kind]}</Text>
          <Title>{notice.title}</Title>
          <Text selectable style={s.body}>
            {notice.body}
          </Text>
          <Quiet>{m.notices.sent(formatInstant(notice.sent_at))}</Quiet>
          <Quiet>{(notice.current ? m.notices.until : m.notices.over)(formatDay(notice.show_until))}</Quiet>
        </View>
      )}
    </Screen>
  );
}

const s = StyleSheet.create({
  part: { gap: 10 },
  row: {
    gap: 3,
    padding: 16,
    borderLeftWidth: 5,
    borderTopLeftRadius: 4,
    borderBottomLeftRadius: 4,
    borderTopRightRadius: radius.panel,
    borderBottomRightRadius: radius.panel,
    backgroundColor: colours.panel,
  },
  pressed: { opacity: 0.6 },
  top: { flexDirection: "row", justifyContent: "space-between", gap: 12 },
  kind: { fontFamily: FONT.plain, fontSize: 14, lineHeight: 20, color: colours.quiet },
  bad: { fontFamily: FONT.heavy, color: colours.bad },
  new: {
    overflow: "hidden",
    paddingHorizontal: 9,
    borderRadius: 99,
    backgroundColor: colours.brick,
    fontFamily: FONT.strong,
    fontSize: 13,
    lineHeight: 20,
    color: "#fff",
  },
  start: { fontFamily: FONT.plain, fontSize: 16, lineHeight: 22, color: colours.ink },
  alarm: { gap: 4, padding: 20, borderRadius: radius.panel, backgroundColor: colours.bad },
  alarmKind: { fontFamily: FONT.strong, fontSize: 15, color: "#fff" },
  alarmTitle: { fontFamily: FONT.heavy, fontSize: 24, lineHeight: 29, color: "#fff" },
  alarmLook: { marginTop: 4, fontFamily: FONT.strong, fontSize: 16, color: "#fff", textDecorationLine: "underline" },
  sheet: {
    gap: 8,
    padding: 20,
    borderTopWidth: 6,
    borderTopLeftRadius: 4,
    borderTopRightRadius: 4,
    borderBottomLeftRadius: radius.panel,
    borderBottomRightRadius: radius.panel,
    backgroundColor: colours.panel,
  },
  body: { marginVertical: 8, fontFamily: FONT.plain, fontSize: 17, lineHeight: 26, color: colours.ink },
});
