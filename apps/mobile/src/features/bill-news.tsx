import type { Schemas } from "@hsp/api-client";
import { formatDay, formatMoney, monthsOf, spanName } from "@hsp/domain";
import { S, useChange, useRead, useSocietyId } from "@hsp/society-client";
import { useFocusEffect, useRouter } from "expo-router";
import { useCallback, useEffect } from "react";

import { Button, Card, Heading, LinkLine } from "../components/ui";
import { m } from "../i18n";
import { useView } from "../services/view";

type Message = Schemas["NotificationView"];

type Bill = Pick<Schemas["InvoiceView"], "starts_on" | "ends_on">;

export const billName = (bill: Bill) => m.dues.billOf(spanName(bill.starts_on, monthsOf(bill.starts_on, bill.ends_on)));

export const useMyBill = (invoice_id: string) =>
  useRead(["my-invoice", invoice_id], (api, path) =>
    api.GET(`${S}/my-invoices/{invoice_id}`, { params: { path: { ...path, invoice_id } } }),
  );
export const useMyReceipt = (receipt_id: string) =>
  useRead(["my-receipt", receipt_id], (api, path) =>
    api.GET(`${S}/my-receipts/{receipt_id}`, { params: { path: { ...path, receipt_id } } }),
  );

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
        <News key={one.id} message={one} first={place === 0} open={() => open(one)} />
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

interface NewsProps {
  message: Message;
  first: boolean;
  open: () => void;
}

const OneNews = ({ message, first, open }: NewsProps) => (
  <LinkLine
    first={first}
    label={`${message.title}. ${message.body}`}
    title={message.title}
    below={message.body}
    onPress={open}
  />
);

/** The server writes its messages in English. In another language the app says the same from the bill or
 * receipt itself, which it reads anyway when somebody opens it. */
function News(props: NewsProps) {
  const { language } = useView();
  const { source_type } = props.message;
  if (language !== "en" && source_type === "billing.invoice") return <BillInWords {...props} />;
  if (language !== "en" && source_type === "payments.receipt") return <ReceiptInWords {...props} />;
  return <OneNews {...props} />;
}

function BillInWords(props: NewsProps) {
  const bill = useMyBill(props.message.source_id).data;
  if (!bill) return <OneNews {...props} />;
  const body = bill.state === "paid" ? m.billState.paid : m.billNews.toPay(formatMoney(bill.payable), formatDay(bill.due_on));
  return <OneNews {...props} message={{ ...props.message, title: billName(bill), body: `${bill.flat}. ${body}` }} />;
}

function ReceiptInWords(props: NewsProps) {
  const receipt = useMyReceipt(props.message.source_id).data;
  if (!receipt) return <OneNews {...props} />;
  const body = m.billNews.paidOn(formatMoney(receipt.amount), formatDay(receipt.receipt_date));
  const title = `${m.receipt.title} ${receipt.number}`;
  return <OneNews {...props} message={{ ...props.message, title, body: [receipt.flat, body].filter(Boolean).join(". ") }} />;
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
