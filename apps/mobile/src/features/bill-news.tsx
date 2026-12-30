import type { Schemas } from "@hsp/api-client";
import { S, useChange, useRead, useSocietyId } from "@hsp/society-client";
import { useFocusEffect, useRouter } from "expo-router";
import { useCallback, useEffect } from "react";

import { Button, Card, Heading, LinkLine } from "../components/ui";
import { m } from "../i18n";

type Message = Schemas["NotificationView"];

const FEW = 3;
const EVERY = 5 * 60_000;

/** Messages about new bills and receipts, the latest first. */
const useNews = () =>
  useRead(
    ["my-notifications", "finance"],
    (api, path) => api.GET(`${S}/my-notifications`, { params: { path, query: { category: "finance" } } }),
    true,
    EVERY,
  ).data;

export const useUnreadBills = () => useNews()?.unread ?? 0;

/** On the first screen, until somebody has opened them or looked at the bills. */
export function BillNews() {
  const router = useRouter();
  const societyId = useSocietyId();
  const news = useNews();
  const rows = news?.items.filter((one) => !one.read_at) ?? [];
  if (!news || rows.length === 0) return null;
  const open = ({ source_type, source_id }: Message) => {
    if (source_type === "billing.invoice")
      router.navigate({ pathname: "/s/[societyId]/bills/[invoiceId]", params: { societyId, invoiceId: source_id } });
    else if (source_type === "payments.receipt")
      router.navigate({ pathname: "/s/[societyId]/receipts/[receiptId]", params: { societyId, receiptId: source_id } });
    // A kind that this version of the app does not know yet.
    else router.navigate({ pathname: "/s/[societyId]/dues", params: { societyId } });
  };
  return (
    <Card>
      <Heading>{m.billNews.title}</Heading>
      {rows.slice(0, FEW).map((one, place) => (
        <LinkLine
          key={one.id}
          first={place === 0}
          label={`${one.title}. ${one.body}`}
          title={one.title}
          below={one.body}
          onPress={() => open(one)}
        />
      ))}
      {news.unread > FEW && (
        <Button
          title={m.billNews.all(news.unread)}
          onPress={() => router.navigate({ pathname: "/s/[societyId]/dues", params: { societyId } })}
        />
      )}
    </Card>
  );
}

/** The bill or receipt itself is on the screen, so the message about it is read. */
export function useReadNews(sourceId: string) {
  const { mutate: read } = useChange<unknown, string>((notification_id) => (api, path) =>
    api.POST(`${S}/my-notifications/{notification_id}/read`, { params: { path: { ...path, notification_id } } }),
  );
  const unread = useNews()?.items.find((one) => one.source_id === sourceId && !one.read_at)?.id;
  useEffect(() => {
    if (unread) read(unread);
  }, [unread, read]);
}

/** The list shows all of them. The tab stays alive behind the others, so this waits until it is seen. */
export function useReadAllNews() {
  const { mutate: read } = useChange<unknown, string>((up_to) => (api, path) =>
    api.POST(`${S}/my-notifications/read`, { params: { path }, body: { up_to, category: "finance" } }),
  );
  const news = useNews();
  const newest = news && news.unread > 0 ? news.items[0]?.id : undefined;
  useFocusEffect(
    useCallback(() => {
      if (newest) read(newest);
    }, [newest, read]),
  );
}
