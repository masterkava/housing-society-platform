import type { Schemas } from "@hsp/api-client";
import { formatDay, formatMoney, howCharged, isNothing, monthAfter, monthsOf, spanName, today } from "@hsp/domain";
import { type Given, pdfName, readPdf, S, useApi, usePages, useRead, useSocietyId } from "@hsp/society-client";
import { useMutation } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import { type ReactNode, useState } from "react";

import {
  Badge,
  Button,
  Card,
  Entry,
  Failure,
  Figure,
  Heading,
  Line,
  LinkLine,
  Loading,
  Notice,
  Quiet,
  Screen,
  Strong,
  Title,
  Words,
} from "../components/ui";
import { m } from "../i18n";
import { savePdf } from "../services/open-paper";
import { Back } from "./back";
import { useReadAllNews, useReadNews } from "./bill-news";
import { SocietyName } from "./societies";

type Account = Schemas["MyAccountView"];
type Bill = Schemas["InvoiceView"];

const BILL_TONES = { unpaid: "warn", part_paid: "blue", paid: "good", cancelled: "plain" } as const;
const PAYMENT_TONES = {
  received: "good", cleared: "good", in_hand: "blue", unidentified: "warn", bounced: "bad", cancelled: "plain",
} as const; // prettier-ignore
const FEW = 4;

const PATHS = {
  bill: "/s/[societyId]/bills/[invoiceId]",
  note: "/s/[societyId]/notes/[noteId]",
  receipt: "/s/[societyId]/receipts/[receiptId]",
  statement: "/s/[societyId]/statements/[accountId]",
} as const;

function useOpen() {
  const router = useRouter();
  const societyId = useSocietyId();
  return {
    bill: (invoiceId: string) => router.navigate({ pathname: PATHS.bill, params: { societyId, invoiceId } }),
    note: (noteId: string) => router.navigate({ pathname: PATHS.note, params: { societyId, noteId } }),
    receipt: (receiptId: string) => router.navigate({ pathname: PATHS.receipt, params: { societyId, receiptId } }),
    statement: (accountId: string) => router.navigate({ pathname: PATHS.statement, params: { societyId, accountId } }),
  };
}

const billName = (bill: Bill) => m.dues.billOf(spanName(bill.starts_on, monthsOf(bill.starts_on, bill.ends_on)));

export function Dues() {
  const query = useRead(["my-dues"], (api, path) => api.GET(`${S}/my-dues`, { params: { path } }));
  const accounts = query.data?.items;
  useReadAllNews();
  return (
    <Screen>
      <SocietyName societyId={useSocietyId()} />
      <Title>{m.dues.title}</Title>
      {query.isPending && <Loading />}
      <Failure error={query.error} retry={() => void query.refetch()} />
      {accounts?.length === 0 && (
        <Card>
          <Heading>{m.dues.none}</Heading>
          <Words>{m.dues.noneHelp}</Words>
        </Card>
      )}
      {accounts?.map((account) => (
        <OneAccount key={account.id} account={account} />
      ))}
      {accounts && accounts.length > 0 && <Receipts />}
    </Screen>
  );
}

function OneAccount({ account }: { account: Account }) {
  const open = useOpen();
  const [all, setAll] = useState(false);
  const owes = !isNothing(account.owed);
  const now = today();
  const bills = all ? account.invoices : account.invoices.slice(0, FEW);
  return (
    <>
      <Card>
        <Heading>{account.flat ?? account.party_name}</Heading>
        {owes ? (
          <>
            <Quiet>{m.dues.toPay}</Quiet>
            <Figure>{formatMoney(account.owed)}</Figure>
          </>
        ) : (
          <Strong>{m.dues.nothing}</Strong>
        )}
        {!isNothing(account.advance) && <Words>{m.dues.advance(formatMoney(account.advance))}</Words>}
        {account.closed_to_bills_on && owes && <Words>{m.dues.sold}</Words>}
        {owes && (
          <>
            {account.dues.map((due) => {
              const title = due.reference ?? m.dues.old;
              const line = {
                title,
                below: (due.due_on < now ? m.dues.late : m.dues.dueOn)(formatDay(due.due_on)),
                end: (
                  <Entry strong>
                    {due.unpaid === due.total
                      ? formatMoney(due.unpaid)
                      : m.dues.part(formatMoney(due.unpaid), formatMoney(due.total))}
                  </Entry>
                ),
              };
              const look = due.source === "invoice" ? open.bill : due.source === "debit_note" ? open.note : undefined;
              return look ? (
                <LinkLine
                  key={due.source_id}
                  {...line}
                  label={`${title}, ${formatMoney(due.unpaid)}`}
                  onPress={() => look(due.source_id)}
                />
              ) : (
                <Line key={due.source_id} {...line} />
              );
            })}
          </>
        )}
        <Button title={m.dues.statement} onPress={() => open.statement(account.id)} />
      </Card>
      <Card>
        <Heading>{m.dues.bills}</Heading>
        {bills.length === 0 && <Quiet>{m.dues.noBills}</Quiet>}
        {bills.map((bill, place) => (
          <LinkLine
            key={bill.id}
            first={place === 0}
            label={`${billName(bill)}, ${m.billState[bill.state]}`}
            title={billName(bill)}
            below={formatMoney(bill.total)}
            end={<Badge tone={BILL_TONES[bill.state]}>{m.billState[bill.state]}</Badge>}
            onPress={() => open.bill(bill.id)}
          />
        ))}
        {!all && account.invoices.length > FEW && <Button title={m.dues.all} onPress={() => setAll(true)} />}
      </Card>
    </>
  );
}

function Receipts() {
  const open = useOpen();
  const query = usePages(
    ["my-receipts"],
    (cursor) => (api, path) =>
      api.GET(`${S}/my-receipts`, { params: { path, query: { limit: FEW, ...(cursor ? { cursor } : {}) } } }),
  );
  return (
    <Card>
      <Heading>{m.dues.receipts}</Heading>
      <Failure error={query.error} retry={() => void query.refetch()} />
      {query.rows?.length === 0 && <Quiet>{m.dues.noReceipts}</Quiet>}
      {query.rows?.map((receipt, place) => (
        <LinkLine
          key={receipt.id}
          first={place === 0}
          label={`${m.receipt.title} ${receipt.number}, ${formatMoney(receipt.amount)}`}
          title={formatDay(receipt.receipt_date)}
          below={m.dues.receiptOf(
            receipt.flat,
            receipt.status === "received" ? m.method[receipt.method] : m.paymentStatus[receipt.status],
          )}
          end={<Entry strong>{formatMoney(receipt.amount)}</Entry>}
          onPress={() => open.receipt(receipt.id)}
        />
      ))}
      {query.hasNextPage && (
        <Button title={m.dues.all} busy={query.isFetchingNextPage} onPress={() => void query.fetchNextPage()} />
      )}
    </Card>
  );
}

/** One thing in full, with the way back. */
function Page<T>(props: {
  query: { data: T | undefined; isPending: boolean; error: Error | null; refetch: () => unknown };
  children: (data: T) => ReactNode;
}) {
  const { query } = props;
  return (
    <Screen>
      <Back to="dues" />
      {query.isPending && <Loading />}
      <Failure error={query.error} retry={() => void query.refetch()} />
      {query.data !== undefined && props.children(query.data)}
    </Screen>
  );
}

const plain = (value: string) => (value.includes(".") ? value.replace(/\.?0+$/, "") : value);

function Download(paper: Given) {
  const api = useApi();
  const society_id = useSocietyId();
  const get = useMutation({
    mutationFn: async () => savePdf(pdfName(m[paper.kind].title, paper.number), await readPdf(api, { society_id }, paper, true)),
  });
  return (
    <>
      <Failure error={get.error} />
      <Button title={m.dues.download} busy={get.isPending} onPress={() => get.mutate()} />
    </>
  );
}

export function OneBill({ invoiceId }: { invoiceId: string }) {
  useReadNews(invoiceId);
  const query = useRead(["my-invoice", invoiceId], (api, path) =>
    api.GET(`${S}/my-invoices/{invoice_id}`, { params: { path: { ...path, invoice_id: invoiceId } } }),
  );
  return (
    <Page query={query}>
      {(bill) => {
        // What had to be paid when the bill came. It says nothing any more once a part is paid.
        const untouched = bill.state === "unpaid";
        const open = untouched || bill.state === "part_paid";
        return (
          <>
            <Title>{billName(bill)}</Title>
            <Card>
              <Quiet>{untouched ? m.bill.payable : m.bill.total}</Quiet>
              <Figure>{formatMoney(untouched ? bill.payable : bill.total)}</Figure>
              {open && <Quiet>{m.bill.dueOn(formatDay(bill.due_on))}</Quiet>}
              <Badge tone={BILL_TONES[bill.state]}>{m.billState[bill.state]}</Badge>
              {bill.state === "part_paid" && <Words>{m.bill.left(formatMoney(bill.unpaid))}</Words>}
              <Download kind="bill" id={bill.id} number={bill.number} />
            </Card>
            <Card>
              {bill.lines.map((line, place) => (
                <Line
                  key={place}
                  first={place === 0}
                  title={<Entry>{line.name}</Entry>}
                  below={line.kind === "charge" ? howCharged(line.inputs) : undefined}
                  end={<Entry>{formatMoney(line.amount)}</Entry>}
                />
              ))}
              <Line title={m.bill.total} end={<Entry strong>{formatMoney(bill.total)}</Entry>} />
              {!isNothing(bill.brought_forward) && (
                <>
                  <Line
                    title={<Entry>{bill.brought_forward.startsWith("-") ? m.bill.beforeAdvance : m.bill.before}</Entry>}
                    end={<Entry>{formatMoney(bill.brought_forward)}</Entry>}
                  />
                  <Line title={m.bill.payable} end={<Entry strong>{formatMoney(bill.payable)}</Entry>} />
                </>
              )}
            </Card>
            {bill.payment_note && open && (
              <Card>
                <Heading>{m.bill.howToPay}</Heading>
                <Words>{bill.payment_note}</Words>
              </Card>
            )}
            {bill.interest.length > 0 && (
              <Card>
                <Heading>{m.bill.interest}</Heading>
                {bill.interest.map((one, place) => (
                  <Line
                    key={place}
                    first={place === 0}
                    title={one.reference ?? m.dues.old}
                    below={m.bill.interestLine(formatMoney(one.principal), one.days, plain(one.percent))}
                    end={<Entry>{formatMoney(one.amount)}</Entry>}
                  />
                ))}
              </Card>
            )}
            <Card>
              <Line first title={bill.number} below={`${m.bill.date}: ${formatDay(bill.bill_date)}`} />
              <Line title={bill.billed_to} below={`${m.bill.to}, ${bill.flat}`} />
            </Card>
          </>
        );
      }}
    </Page>
  );
}

export function OneNote({ noteId }: { noteId: string }) {
  const query = useRead(["my-note", noteId], (api, path) =>
    api.GET(`${S}/my-billing-notes/{note_id}`, { params: { path: { ...path, note_id: noteId } } }),
  );
  return (
    <Page query={query}>
      {(note) => (
        <>
          <Title>{m.noteKind[note.kind]}</Title>
          <Card>
            <Figure>{formatMoney(note.total)}</Figure>
            <Line title={m.noteCause[note.cause]} below={note.reason} />
            <Line title={note.number} below={`${m.bill.date}: ${formatDay(note.note_date)}`} />
          </Card>
          <Card>
            {note.lines.map((line, place) => (
              <Line
                key={place}
                first={place === 0}
                title={<Entry>{line.name}</Entry>}
                end={<Entry>{formatMoney(line.amount)}</Entry>}
              />
            ))}
          </Card>
        </>
      )}
    </Page>
  );
}

export function OneReceipt({ receiptId }: { receiptId: string }) {
  useReadNews(receiptId);
  const query = useRead(["my-receipt", receiptId], (api, path) =>
    api.GET(`${S}/my-receipts/{receipt_id}`, { params: { path: { ...path, receipt_id: receiptId } } }),
  );
  return (
    <Page query={query}>
      {(receipt) => (
        <>
          <Title>{m.receipt.title}</Title>
          {(receipt.status === "bounced" || receipt.status === "cancelled") && (
            <Notice tone="bad">{m.receipt.void}</Notice>
          )}
          {receipt.status === "in_hand" && <Notice tone="warn">{m.receipt.subject}</Notice>}
          <Card>
            <Figure>{formatMoney(receipt.amount)}</Figure>
            <Badge tone={PAYMENT_TONES[receipt.status]}>{m.paymentStatus[receipt.status]}</Badge>
            {receipt.payment_total !== receipt.amount && (
              <Words>{m.receipt.of(formatMoney(receipt.payment_total))}</Words>
            )}
            <Download kind="receipt" id={receipt.id} number={receipt.number} />
          </Card>
          <Card>
            {(
              [
                [m.receipt.title, receipt.number],
                [m.receipt.from, receipt.member],
                [m.receipt.flat, receipt.flat],
                [m.receipt.date, formatDay(receipt.receipt_date)],
                [m.receipt.how, m.method[receipt.method]],
                [m.receipt.reference, receipt.reference],
                [m.receipt.advance, isNothing(receipt.advance) ? null : formatMoney(receipt.advance)],
              ] as const
            )
              .filter(([, value]) => value)
              .map(([name, value], place) => (
                <Line key={name} first={place === 0} title={<Quiet>{name}</Quiet>} end={<Strong>{value}</Strong>} />
              ))}
          </Card>
        </>
      )}
    </Page>
  );
}

type Row = Schemas["StatementRowView"];

export function Statement({ accountId }: { accountId: string }) {
  const open = useOpen();
  const [asked] = useState(() => ({ start: monthAfter(today(), -11), end: today() }));
  const query = useRead(["my-dues", accountId, "statement", asked], (api, path) =>
    api.GET(`${S}/my-dues/{account_id}/statement`, {
      params: { path: { ...path, account_id: accountId }, query: asked },
    }),
  );
  const looks: Partial<Record<Row["kind"], (id: string) => void>> = {
    invoice: open.bill,
    credit_note: open.note,
    debit_note: open.note,
    receipt: open.receipt,
  };
  return (
    <Page query={query}>
      {(statement) => (
        <>
          <Title>{m.statement.title}</Title>
          <Quiet>{m.statement.lead}</Quiet>
          <Card>
            {statement.rows.length === 0 && <Quiet>{m.statement.none}</Quiet>}
            {[...statement.rows].reverse().map((row, place) => {
              const look = looks[row.kind];
              const line = {
                first: place === 0,
                title: m.statementRow[row.kind],
                below: `${formatDay(row.on)}\n${
                  row.balance.startsWith("-")
                    ? m.statement.ahead(formatMoney(row.balance.slice(1)))
                    : m.statement.owed(formatMoney(row.balance))
                }`,
                end: <Entry strong>{formatMoney(row.amount)}</Entry>,
              };
              return look ? (
                <LinkLine
                  key={place}
                  {...line}
                  label={`${line.title}, ${formatDay(row.on)}, ${formatMoney(row.amount)}`}
                  onPress={() => look(row.source_id)}
                />
              ) : (
                <Line key={place} {...line} />
              );
            })}
            {!isNothing(statement.opening) && (
              <Line title={m.statement.opening} end={<Entry>{formatMoney(statement.opening)}</Entry>} />
            )}
          </Card>
        </>
      )}
    </Page>
  );
}
