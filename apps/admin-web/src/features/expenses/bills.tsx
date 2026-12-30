import { formatDay, formatMoney, isNothing, result, today } from "@hsp/domain";
import { Badge, Button, Failure, Loading } from "@hsp/ui-web";
import { useMutation } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { useDeferredValue, useState } from "react";

import { S, showFile, typeOf, useApi, useChange, useMay, usePages, useRead, useSocietyId } from "../../app/api";
import { FormDialog, ReasonDialog, required, Text } from "../../app/form";
import { m } from "../../i18n";
import { Facts, Figure } from "../books/shared";
import { BillFigures, BillWarnings } from "./figures";
import { type Bill, CancelAsked, useMayAlone, useWaiting, WhoDecided, whyTwo } from "./shared";

type Show = keyof typeof m.vendorBills.show;

export const BILL_TONES = {
  draft: "plain",
  submitted: "warn",
  seconding: "warn",
  posted: "good",
  withdrawn: "plain",
  cancelled: "bad",
} as const;

export const vendorBillSearch = (search: Record<string, unknown>): { show?: Show } =>
  typeof search.show === "string" && search.show in m.vendorBills.show && search.show !== "all"
    ? { show: search.show as Show }
    : {};

export function VendorBillsPage({ show = "all" }: { show?: Show | undefined }) {
  const params = { societyId: useSocietyId() };
  const mayPrepare = useMay("expenses.invoice.prepare");
  const waiting = useWaiting().data;
  const [text, setText] = useState("");
  const count = (one: Show) => (one === "waiting" && waiting ? waiting.bills + waiting.bills_second : 0);
  return (
    <>
      <div className="page-head">
        <h1>{m.vendorBills.title}</h1>
        {mayPrepare && (
          <Link className="button main" to="/s/$societyId/vendor-bills/new" params={params}>
            {m.vendorBills.add}
          </Link>
        )}
      </div>
      <nav className="tabs" aria-label={m.vendorBills.title}>
        {(Object.keys(m.vendorBills.show) as Show[]).map((one) => (
          <Link
            key={one}
            to="/s/$societyId/vendor-bills"
            params={params}
            search={one === "all" ? {} : { show: one }}
            className="tab"
            aria-current={one === show ? "page" : undefined}
          >
            {m.vendorBills.show[one]}
            {count(one) > 0 && <span className="count">{count(one)}</span>}
          </Link>
        ))}
      </nav>
      <input
        type="search"
        className="search"
        aria-label={m.vendorBills.search}
        placeholder={m.vendorBills.search}
        value={text}
        maxLength={60}
        onChange={(event) => setText(event.target.value)}
      />
      <BillTable show={show} search={text} />
    </>
  );
}

export function BillTable({ show = "all", search = "", vendorId }: { show?: Show; search?: string; vendorId?: string }) {
  const societyId = useSocietyId();
  const text = useDeferredValue(search.trim());
  const query = usePages(["expenses", "bills", show, text, vendorId], (cursor) => (api, path) =>
    api.GET(`${S}/vendor-bills`, {
      params: {
        path,
        query: {
          show,
          limit: 50,
          ...(text ? { search: text } : {}),
          ...(vendorId ? { vendor_id: vendorId } : {}),
          ...(cursor ? { cursor } : {}),
        },
      },
    }),
  );
  if (query.isError) return <Failure error={query.error} />;
  if (!query.rows) return <Loading />;
  if (query.rows.length === 0) return <p className="quiet">{m.vendorBills.none}</p>;
  return (
    <>
      <div className="scroll">
        <table className="figures-table">
          <thead>
            <tr>
              <th scope="col">{m.vendorBills.date}</th>
              <th scope="col">{m.vendorBills.vendor}</th>
              <th scope="col">{m.vendorBills.state}</th>
              <th scope="col" className="figure">
                {m.vendorBills.total}
              </th>
              <th scope="col" className="figure">
                {m.vendorBills.unpaid}
              </th>
            </tr>
          </thead>
          <tbody>
            {query.rows.map((bill) => (
              <tr key={bill.id}>
                <td className="nowrap">
                  {formatDay(bill.invoice_date)}
                  <span className="quiet under">{m.vendorPayments.due(formatDay(bill.due_on))}</span>
                </td>
                <th scope="row">
                  <Link to="/s/$societyId/vendor-bills/$billId" params={{ societyId, billId: bill.id }}>
                    {m.vendorBills.of(bill.vendor, bill.their_number)}
                  </Link>
                  <span className="quiet under">{bill.narration}</span>
                </th>
                <td>
                  <Badge tone={BILL_TONES[bill.status]}>{m.vendorBills.status[bill.status]}</Badge>
                  {bill.kind === "credit_note" && <span className="quiet under">{m.vendorBills.kind.credit_note}</span>}
                </td>
                <Figure of={bill.total} />
                <Figure of={bill.unpaid} blank />
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {query.hasNextPage && (
        <Button busy={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
    </>
  );
}

type Step = "approve" | "second" | "reject" | "ask" | "cancel" | "keep";

export const useBill = (billId: string, enabled = true) =>
  useRead(
    ["expenses", "bill", billId],
    (api, path) => api.GET(`${S}/vendor-bills/{bill_id}`, { params: { path: { ...path, bill_id: billId } } }),
    enabled,
  );

export function VendorBillPage({ billId }: { billId: string }) {
  const societyId = useSocietyId();
  const [step, setStep] = useState<Step | null>(null);
  const query = useBill(billId);
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const bill = query.data;
  const figures = bill.now?.figures;
  return (
    <>
      <Link to="/s/$societyId/vendor-bills" params={{ societyId }} className="back">
        {m.vendorBills.title}
      </Link>
      <div className="page-head">
        <h1>{m.vendorBills.of(bill.vendor, bill.their_number)}</h1>
        <Badge tone={BILL_TONES[bill.status]}>{m.vendorBills.status[bill.status]}</Badge>
      </div>
      {bill.status === "draft" && bill.decision_reason && (
        <p className="notice warn">{m.decided.sentBack(bill.decision_reason)}</p>
      )}
      {(bill.status === "submitted" || bill.status === "seconding") && bill.second_reasons.length > 0 && (
        <p className="notice warn">{whyTwo(bill.second_reasons)}</p>
      )}
      <CancelAsked of={bill} />
      {bill.now && <BillWarnings preview={bill.now} />}
      <section className="panel">
        <Facts
          items={[
            [m.vendorBills.narration, bill.narration],
            [m.vendorBills.date, formatDay(bill.invoice_date)],
            [m.vendorBills.due, formatDay(bill.due_on)],
            [m.vendorBills.number, bill.number],
            [m.vendorBills.resolution, bill.resolution],
            [m.vendorBills.retentionDue, bill.retention_due_on && formatDay(bill.retention_due_on)],
            [m.vendorBills.unpaid, bill.status === "posted" && bill.kind === "invoice" && (isNothing(bill.unpaid) ? m.vendorBills.paidUp : formatMoney(bill.unpaid))],
          ]}
        />
        {bill.reverse_charge && <p className="spaced">{m.vendorBills.reverse}</p>}
        {bill.file_name && <OpenFile bill={bill} name={bill.file_name} />}
        <WhoDecided of={bill} />
      </section>
      <div className="scroll">
        <table className="figures-table">
          <caption>{m.vendorBills.lines}</caption>
          <thead>
            <tr>
              <th scope="col">{m.vendorBills.account}</th>
              <th scope="col">{m.vendorBills.fund}</th>
              <th scope="col" className="figure">
                {m.vendorBills.amount}
              </th>
              <th scope="col" className="figure">
                {m.vendorBills.gst}
              </th>
            </tr>
          </thead>
          <tbody>
            {bill.lines.map((line, place) => (
              <tr key={place}>
                <th scope="row">
                  {line.account}
                  <span className="quiet under">{line.description}</span>
                </th>
                <td>{line.fund}</td>
                <Figure of={line.amount} />
                <Figure of={line.gst} blank />
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {figures ? (
        <BillFigures figures={figures} />
      ) : (
        bill.payable !== null && (
          <BillFigures
            figures={{
              taxable: bill.taxable ?? "0.00",
              gst: bill.gst ?? "0.00",
              total: bill.total,
              tds: bill.tds ?? "0.00",
              retention: bill.retention,
              advance_used: bill.advance_used ?? "0.00",
              payable: bill.payable,
            }}
          />
        )
      )}
      {bill.entry_id && <EntryLink entryId={bill.entry_id} />}
      <Actions bill={bill} choose={setStep} />
      {step && <StepDialog bill={bill} step={step} close={() => setStep(null)} />}
    </>
  );
}

/** Only for those who read the books. */
export function EntryLink({ entryId }: { entryId: string }) {
  const societyId = useSocietyId();
  if (!useMay("accounting.journal.read")) return null;
  return (
    <p>
      <Link to="/s/$societyId/entries/$entryId" params={{ societyId, entryId }}>
        {m.decided.seeEntry}
      </Link>
    </p>
  );
}

function OpenFile({ bill, name }: { bill: Bill; name: string }) {
  const api = useApi();
  const params = { path: { society_id: useSocietyId(), bill_id: bill.id } };
  const open = useMutation({
    mutationFn: () =>
      showFile({ file_name: name, content_type: typeOf(name) }, () => result(api.POST(`${S}/vendor-bills/{bill_id}/link`, { params }))),
  });
  return (
    <p className="spaced">
      <Button busy={open.isPending} onClick={() => open.mutate()}>
        {m.vendorBills.openFile(name)}
      </Button>
      {open.isError && <Failure error={open.error} />}
    </p>
  );
}

function Actions({ bill, choose }: { bill: Bill; choose: (step: Step) => void }) {
  const societyId = useSocietyId();
  const navigate = useNavigate();
  const mayPrepare = useMay("expenses.invoice.prepare");
  const mayApprove = useMay("expenses.invoice.approve");
  const maySecond = useMay("expenses.invoice.second");
  const mayPay = useMay("expenses.payment.prepare");
  const move = useChange<Bill, "submit" | "withdraw">(
    (what) => (api, path) =>
      api.POST(`${S}/vendor-bills/{bill_id}/${what}`, { params: { path: { ...path, bill_id: bill.id } } }),
    (saved) => saved.status === "withdrawn" && void navigate({ to: "/s/$societyId/vendor-bills", params: { societyId } }),
  );
  const { status } = bill;
  const mine = status === "submitted" && mayApprove && bill.prepared_by_me;
  const alone = useMayAlone(mine);
  const first = status === "submitted" && mayApprove && (!mine || alone);
  const second = status === "seconding" && maySecond && !bill.approved_by_me;
  return (
    <>
      {move.isError && <Failure error={move.error} />}
      <div className="actions">
        {first && (
          <Button look="main" onClick={() => choose("approve")}>
            {m.vendorBills.approve}
          </Button>
        )}
        {second && (
          <Button look="main" onClick={() => choose("second")}>
            {m.vendorBills.second}
          </Button>
        )}
        {(first || second) && !bill.prepared_by_me && (
          <Button onClick={() => choose("reject")}>{m.vendorBills.reject}</Button>
        )}
        {status === "draft" && mayPrepare && (
          <>
            <Button look="main" busy={move.isPending} onClick={() => move.mutate("submit")}>
              {m.vendorBills.handIn}
            </Button>
            <Link className="button plain" to="/s/$societyId/vendor-bills/$billId/edit" params={{ societyId, billId: bill.id }}>
              {m.common.change}
            </Link>
          </>
        )}
        {(status === "draft" || status === "submitted" || status === "seconding") && mayPrepare && (
          <Button busy={move.isPending} onClick={() => move.mutate("withdraw")}>
            {status === "draft" ? m.vendorBills.drop : m.vendorBills.takeBack}
          </Button>
        )}
        {status === "posted" && bill.kind === "invoice" && (
          <>
            {mayPay && !isNothing(bill.unpaid) && (
              <Link className="button main" to="/s/$societyId/vendor-payments/new" params={{ societyId }} search={{ vendor: bill.vendor_id }}>
                {m.vendorBills.pay}
              </Link>
            )}
            {mayPrepare && (
              <Link className="button plain" to="/s/$societyId/vendor-bills/new" params={{ societyId }} search={{ against: bill.id }}>
                {m.vendorBills.addNote}
              </Link>
            )}
          </>
        )}
        <CancelActions of={bill} open={status === "posted"} mayAsk={mayPrepare} mayDecide={mayApprove} choose={choose} />
      </div>
      {mine && !alone && <p className="quiet">{m.decided.needsOther}</p>}
    </>
  );
}

export function CancelActions(props: {
  of: { cancel_asked: boolean; cancel_asked_by_me: boolean };
  open: boolean;
  mayAsk: boolean;
  mayDecide: boolean;
  choose: (step: "ask" | "cancel" | "keep") => void;
}) {
  if (!props.open) return null;
  if (!props.of.cancel_asked)
    return props.mayAsk && <Button onClick={() => props.choose("ask")}>{m.decided.askCancel}</Button>;
  if (!props.mayDecide || props.of.cancel_asked_by_me) return null;
  return (
    <>
      <Button look="danger" onClick={() => props.choose("cancel")}>
        {m.decided.cancel}
      </Button>
      <Button onClick={() => props.choose("keep")}>{m.decided.keep}</Button>
    </>
  );
}

function StepDialog({ bill, step, close }: { bill: Bill; step: Step; close: () => void }) {
  const params = { path: { society_id: useSocietyId(), bill_id: bill.id } };
  if (step === "ask")
    return (
      <FormDialog<Bill>
        title={m.decided.askCancel}
        close={close}
        send={(values) => (api) =>
          api.POST(`${S}/vendor-bills/{bill_id}/request-cancel`, {
            params,
            body: { on: required(values, "on"), reason: required(values, "reason") },
          })
        }
      >
        <CancelFields />
      </FormDialog>
    );
  if (step === "reject" || step === "keep")
    return (
      <ReasonDialog<Bill>
        title={step === "reject" ? m.vendorBills.reject : m.decided.keep}
        submit={step === "reject" ? m.vendorBills.reject : m.decided.keep}
        {...(step === "reject" ? { help: m.vendorBills.rejectHelp } : {})}
        close={close}
        send={(reason) => (api) =>
          api.POST(`${S}/vendor-bills/{bill_id}/${step === "reject" ? "reject" : "refuse-cancel"}`, { params, body: { reason } })
        }
      />
    );
  const title = { approve: m.vendorBills.approve, second: m.vendorBills.second, cancel: m.decided.cancel }[step];
  return (
    <FormDialog<Bill>
      title={title}
      submit={title}
      close={close}
      {...(step === "cancel" ? { look: "danger" as const } : {})}
      send={() => (api) => api.POST(`${S}/vendor-bills/{bill_id}/${step}`, { params })}
    >
      <p>
        <strong>{m.vendorBills.of(bill.vendor, bill.their_number)}</strong>, {formatMoney(bill.total)}
      </p>
      <p>
        {step === "cancel"
          ? m.decided.askCancelHelp
          : step === "approve" && bill.second_reasons.length
            ? whyTwo(bill.second_reasons)
            : m.vendorBills.approveHelp}
      </p>
    </FormDialog>
  );
}

export function CancelFields() {
  return (
    <>
      <p>{m.decided.askCancelHelp}</p>
      <Text name="on" label={m.decided.on} type="date" required defaultValue={today()} max={today()} />
      <Text name="reason" label={m.common.reason} required minLength={3} maxLength={500} />
    </>
  );
}
