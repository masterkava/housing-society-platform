import type { Schemas } from "@hsp/api-client";
import { ApiError, fieldErrors, formatDay, formatMoney } from "@hsp/domain";
import { Badge, Button, Dialog, Failure, Loading } from "@hsp/ui-web";
import { Link } from "@tanstack/react-router";
import { useDeferredValue, useState } from "react";

import { S, useChange, useMay, usePages, useRead, useSocietyId } from "../../app/api";
import { entry, FormErrors, FormDialog, Pick, required, Text } from "../../app/form";
import { m } from "../../i18n";
import { type Share, SharesEditor, sharesOf } from "../billing/shares";
import { useAccounts } from "../books/shared";
import { type BankAccount, type BookItem, moved, Movement, type StatementLine } from "./shared";

type Suggestion = Schemas["SuggestionView"];
type Together = Schemas["TogetherInput"];
type Step = { what: "find" | "receipt" | "voucher"; lines: StatementLine[] };

const useLines = (accountId: string, show: "open" | "matched", search: string) =>
  usePages(["bank", "lines", accountId, show, search], (cursor) => (api, path) =>
    api.GET(`${S}/bank-accounts/{account_id}/statement-lines`, {
      params: {
        path: { ...path, account_id: accountId },
        query: { show, limit: 50, ...(search ? { search } : {}), ...(cursor ? { cursor } : {}) },
      },
    }),
  );

const useMatch = (accountId: string, done?: () => void) =>
  useChange<Schemas["MatchedView"], Together[]>(
    (matches) => (api, path) =>
      api.POST(`${S}/bank-accounts/{account_id}/matches`, {
        params: { path: { ...path, account_id: accountId } },
        body: { matches },
      }),
    done,
  );

const clearOf = (line: StatementLine) =>
  line.suggestions.find((one) => one.kind === "entry" && one.clear && one.item_id) ?? null;

function Search({ label, value, change }: { label: string; value: string; change: (text: string) => void }) {
  return (
    <input
      type="search"
      className="search"
      aria-label={label}
      placeholder={label}
      value={value}
      maxLength={60}
      onChange={(event) => change(event.target.value)}
    />
  );
}

/** What the bank shows and nobody has explained yet. */
export function ToExplain({ account }: { account: BankAccount }) {
  const accountId = account.id!;
  const mayPrepare = useMay("payments.reconciliation.prepare");
  const [text, setText] = useState("");
  const [ticked, setTicked] = useState<string[]>([]);
  const [step, setStep] = useState<Step | null>(null);
  const query = useLines(accountId, "open", useDeferredValue(text.trim()));
  const match = useMatch(accountId, () => setTicked([]));
  const again = useChange<Schemas["MatchedView"]>(
    () => (api, path) =>
      api.POST(`${S}/bank-accounts/{account_id}/match-again`, { params: { path: { ...path, account_id: accountId } } }),
  );
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const lines = query.rows ?? [];
  const chosen = lines.filter((line) => ticked.includes(line.id));
  const clear = lines.flatMap((line) => {
    const fit = clearOf(line);
    return fit ? [{ line_ids: [line.id], item_ids: [fit.item_id!] }] : [];
  });
  if (lines.length === 0 && !text)
    return (
      <div className="empty">
        <h2>{m.bank.allDone}</h2>
        <p>{m.bank.allDoneHelp}</p>
      </div>
    );
  return (
    <>
      <p className="quiet">{m.bank.openHelp}</p>
      {mayPrepare && (
        <div className="actions above">
          {clear.length > 0 && (
            <Button look="main" busy={match.isPending} title={m.bank.acceptHelp} onClick={() => match.mutate(clear)}>
              {m.bank.acceptAll(clear.length)}
            </Button>
          )}
          <Button busy={again.isPending} onClick={() => again.mutate()}>
            {m.bank.again}
          </Button>
        </div>
      )}
      {again.data && <p role="status">{m.bank.againDone(again.data.matched)}</p>}
      {(match.isError || again.isError) && <Failure error={(match.error ?? again.error)!} />}
      <Search label={m.bank.search} value={text} change={setText} />
      {lines.length === 0 && <p className="quiet">{m.bank.nothing}</p>}
      <ul className="bank-lines">
        {lines.map((line) => (
          <li key={line.id}>
            <div className="bank-line">
              {mayPrepare && (
                <input
                  type="checkbox"
                  aria-label={m.bank.tick(`${line.description}, ${moved(line.amount)}`)}
                  checked={ticked.includes(line.id)}
                  onChange={(event) =>
                    setTicked(event.target.checked ? [...ticked, line.id] : ticked.filter((one) => one !== line.id))
                  }
                />
              )}
              <Movement on={line.on} amount={line.amount} text={line.description} reference={line.reference} />
            </div>
            <LineAnswer
              line={line}
              busy={match.isPending}
              accept={(fit) => match.mutate([{ line_ids: [line.id], item_ids: [fit.item_id!] }])}
              choose={(what) => setStep({ what, lines: [line] })}
            />
          </li>
        ))}
      </ul>
      {query.hasNextPage && (
        <Button busy={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
      {chosen.length > 0 && (
        <div className="chosen-bar" role="region" aria-label={m.bank.ticked(chosen.length)}>
          <strong>{m.bank.ticked(chosen.length)}</strong>
          <span className="row-actions">
            <Button onClick={() => setStep({ what: "find", lines: chosen })}>{m.bank.find}</Button>
            <Button onClick={() => setStep({ what: "voucher", lines: chosen })}>{m.bank.voucherTitle}</Button>
            {chosen.length > 1 && (
              <Button busy={match.isPending} onClick={() => match.mutate([{ line_ids: chosen.map((one) => one.id), item_ids: [] }])}>
                {m.bank.cancelOut}
              </Button>
            )}
            <button type="button" className="as-link" onClick={() => setTicked([])}>
              {m.bank.untick}
            </button>
          </span>
        </div>
      )}
      {step && <StepDialog accountId={accountId} step={step} done={() => setTicked([])} close={() => setStep(null)} />}
    </>
  );
}

/** What the line may be, and what else can be done with it. */
function LineAnswer(props: {
  line: StatementLine;
  busy: boolean;
  accept: (fit: Suggestion) => void;
  choose: (what: Step["what"]) => void;
}) {
  const { line } = props;
  const societyId = useSocietyId();
  const mayPrepare = useMay("payments.reconciliation.prepare");
  const mayRecord = useMay("payments.receipt.record");
  const into = !line.amount.startsWith("-");
  if (line.voucher_id)
    return (
      <p className="answer">
        {m.bank.voucher}{" "}
        <Link to="/s/$societyId/vouchers/$voucherId" params={{ societyId, voucherId: line.voucher_id }}>
          {m.bank.voucherLink}
        </Link>
      </p>
    );
  return (
    <div className="answer">
      {line.suggestions.map((fit) => (
        <div className="fit" key={fit.item_id ?? fit.payment_id}>
          {fit.kind === "entry" ? (
            <>
              <span>
                <span className="quiet">{fit.clear ? m.bank.looksLike : m.bank.mayBe}</span> <strong>{fit.who ?? fit.text}</strong>
                <span className="quiet under">
                  {[
                    formatDay(fit.on),
                    fit.who && fit.text,
                    fit.reference,
                    fit.same_reference && m.bank.sameNumber,
                    fit.same_name && m.bank.sameName,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
              </span>
              {mayPrepare && (
                <Button busy={props.busy} onClick={() => props.accept(fit)}>
                  {m.bank.belongs}
                </Button>
              )}
            </>
          ) : (
            <Cheque line={line} fit={fit} />
          )}
        </div>
      ))}
      <span className="row-actions">
        {mayPrepare && (
          <button type="button" className="as-link" onClick={() => props.choose("find")}>
            {m.bank.find}
          </button>
        )}
        {into && mayRecord && (
          <button type="button" className="as-link" onClick={() => props.choose("receipt")}>
            {m.bank.receipt}
          </button>
        )}
        {mayPrepare && (
          <button type="button" className="as-link" onClick={() => props.choose("voucher")}>
            {into ? m.bank.interest : m.bank.charge}
          </button>
        )}
      </span>
    </div>
  );
}

/** A cheque in hand that the bank has now, or one that it has sent back. */
function Cheque({ line, fit }: { line: StatementLine; fit: Suggestion }) {
  const societyId = useSocietyId();
  const mayConfirm = useMay("payments.deposit.confirm");
  const clear = useChange<Schemas["PaymentView"]>(
    () => (api, path) =>
      api.POST(`${S}/statement-lines/{line_id}/clear-cheque`, {
        params: { path: { ...path, line_id: line.id } },
        body: { payment_id: fit.payment_id! },
      }),
  );
  const number = fit.reference ?? "";
  if (fit.kind === "returned")
    return (
      <>
        <strong>{m.bank.returned(number, fit.who)}</strong>
        <Link to="/s/$societyId/receipts/payments/$paymentId" params={{ societyId, paymentId: fit.payment_id! }}>
          {m.bank.recordReturn}
        </Link>
      </>
    );
  return (
    <>
      <span>
        <span className="quiet">{fit.clear ? m.bank.looksLike : m.bank.mayBe}</span>{" "}
        <strong>{m.bank.cheque(number, fit.who, formatDay(fit.on))}</strong>
        {(!mayConfirm || fit.taken_by_me) && (
          <span className="quiet under">{mayConfirm ? m.bank.clearedOther : m.bank.clearedTreasurer}</span>
        )}
        {clear.isError && <Failure error={clear.error} />}
      </span>
      {mayConfirm && !fit.taken_by_me && (
        <Button busy={clear.isPending} onClick={() => clear.mutate()}>
          {m.bank.cleared}
        </Button>
      )}
    </>
  );
}

function StepDialog({ accountId, step, done, close }: { accountId: string; step: Step; done: () => void; close: () => void }) {
  if (step.what === "find") return <FindDialog accountId={accountId} lines={step.lines} done={done} close={close} />;
  if (step.what === "voucher") return <VoucherDialog accountId={accountId} lines={step.lines} done={done} close={close} />;
  return <ReceiptDialog line={step.lines[0]!} close={close} />;
}

const useItems = (accountId: string, search: string) =>
  useRead(["bank", "items", accountId, search], (api, path) =>
    api.GET(`${S}/bank-accounts/{account_id}/book-items`, {
      params: { path: { ...path, account_id: accountId }, query: { limit: 100, ...(search ? { search } : {}) } },
    }),
  );

function FindDialog(props: { accountId: string; lines: StatementLine[]; done: () => void; close: () => void }) {
  const [text, setText] = useState("");
  const [chosen, setChosen] = useState<BookItem[]>([]);
  const query = useItems(props.accountId, useDeferredValue(text.trim()));
  const match = useMatch(props.accountId, () => {
    props.done();
    props.close();
  });
  // What was chosen stays in sight, whatever is searched for next.
  const others = (query.data?.items ?? []).filter((item) => !chosen.some((one) => one.id === item.id));
  return (
    <Dialog title={m.bank.findTitle} close={props.close} wide>
      <h3>{m.bank.fromBank}</h3>
      <ul className="movements">
        {props.lines.map((line) => (
          <li key={line.id}>
            <Movement on={line.on} amount={line.amount} text={line.description} reference={line.reference} />
          </li>
        ))}
      </ul>
      <h3>{m.bank.fromBooks}</h3>
      <p className="quiet">{m.bank.findHelp}</p>
      <Search label={m.bank.searchBooks} value={text} change={setText} />
      {query.isError && <Failure error={query.error} />}
      {query.isPending && <Loading />}
      {query.data && others.length + chosen.length === 0 && <p>{text ? m.bank.nothing : m.bank.noItems}</p>}
      <ul className="movements choosing">
        {[...chosen, ...others].map((item) => (
          <li key={item.id}>
            <label>
              <input
                type="checkbox"
                checked={chosen.includes(item)}
                onChange={(event) =>
                  setChosen(event.target.checked ? [...chosen, item] : chosen.filter((one) => one !== item))
                }
              />
              <Movement on={item.on} amount={item.amount} text={item.text} who={item.who} reference={item.reference ?? item.number} />
            </label>
          </li>
        ))}
      </ul>
      {query.data && query.data.total > query.data.items.length && (
        <p className="quiet">{m.bank.moreItems(query.data.items.length, query.data.total)}</p>
      )}
      {match.isError && <Failure error={match.error} />}
      <div className="actions">
        <Button
          look="main"
          busy={match.isPending}
          disabled={chosen.length === 0}
          onClick={() => match.mutate([{ line_ids: props.lines.map((one) => one.id), item_ids: chosen.map((one) => one.id) }])}
        >
          {m.bank.sameMoney}
        </Button>
        <Button onClick={props.close}>{m.common.cancel}</Button>
      </div>
    </Dialog>
  );
}

function ReceiptDialog({ line, close }: { line: StatementLine; close: () => void }) {
  const [shares, setShares] = useState<Share[]>([]);
  const save = useChange<Schemas["PaymentView"], Schemas["LineReceiptInput"]>(
    (body) => (api, path) =>
      api.POST(`${S}/statement-lines/{line_id}/receipt`, { params: { path: { ...path, line_id: line.id } }, body }),
    close,
  );
  const looks = save.error instanceof ApiError && ["payments.may_be_recorded", "payments.looks_recorded"].includes(save.error.code);
  return (
    <Dialog title={m.bank.receiptTitle(formatMoney(line.amount))} close={close} wide>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          const values = new FormData(event.currentTarget);
          save.mutate({
            shares: sharesOf(shares, line.amount),
            payer: entry(values, "payer"),
            note: entry(values, "note"),
            not_the_same: false,
          });
        }}
      >
        <Movement on={line.on} amount={line.amount} text={line.description} reference={line.reference} />
        <p className="spaced">{m.bank.receiptHelp}</p>
        <FormErrors value={fieldErrors(save.error)}>
          <SharesEditor shares={shares} change={setShares} />
          <Text name="payer" label={m.receipts.payer} help={m.receipts.payerHelp} maxLength={100} />
          <Text name="note" label={m.receipts.note} maxLength={500} />
        </FormErrors>
        {looks ? (
          <div className="notice warn" role="alert">
            <p>
              <strong>{m.bank.looks}</strong>
            </p>
            <p>{m.bank.looksHelp}</p>
            <Button busy={save.isPending} onClick={() => save.mutate({ ...save.variables!, not_the_same: true })}>
              {m.bank.another}
            </Button>
          </div>
        ) : (
          save.isError && <Failure error={save.error} />
        )}
        <div className="actions">
          <Button type="submit" look="main" busy={save.isPending}>
            {m.bank.receiptGive}
          </Button>
          <Button onClick={close}>{m.common.cancel}</Button>
        </div>
      </form>
    </Dialog>
  );
}

function VoucherDialog(props: { accountId: string; lines: StatementLine[]; done: () => void; close: () => void }) {
  const accounts = useAccounts().data?.items ?? [];
  const into = props.lines.every((line) => !line.amount.startsWith("-"));
  // Money that came in is mostly interest, and money that went out mostly a charge.
  const kinds = into ? (["income", "expense"] as const) : (["expense", "income"] as const);
  const options = Object.fromEntries([
    ["", m.common.choose],
    ...kinds.flatMap((kind) =>
      accounts
        .filter((one) => one.type === kind && one.active && !one.heading && !one.control)
        .map((one) => [one.id, `${one.code} ${one.name}`]),
    ),
  ]) as Record<string, string>;
  return (
    <FormDialog<Schemas["MatchedView"]>
      title={m.bank.voucherTitle}
      submit={m.bank.voucherMake}
      close={props.close}
      done={props.done}
      send={(values) => (api, path) =>
        api.POST(`${S}/bank-accounts/{account_id}/line-vouchers`, {
          params: { path: { ...path, account_id: props.accountId } },
          body: {
            line_ids: props.lines.map((one) => one.id),
            account_id: required(values, "account_id"),
            narration: required(values, "narration"),
          },
        })
      }
    >
      <ul className="movements">
        {props.lines.map((line) => (
          <li key={line.id}>
            <Movement on={line.on} amount={line.amount} text={line.description} reference={line.reference} />
          </li>
        ))}
      </ul>
      <Pick name="account_id" label={m.bank.voucherAccount} options={options} required />
      <Text
        name="narration"
        label={m.bank.voucherText}
        required
        minLength={3}
        maxLength={500}
        defaultValue={into ? m.bank.bankInterest : m.bank.bankCharges}
      />
      <p className="quiet">{m.bank.voucherHelp}</p>
    </FormDialog>
  );
}

/** What the books have and the bank has not shown. */
export function InBooks({ accountId }: { accountId: string }) {
  const societyId = useSocietyId();
  const mayPrepare = useMay("payments.reconciliation.prepare");
  const [text, setText] = useState("");
  const query = useItems(accountId, useDeferredValue(text.trim()));
  const match = useMatch(accountId);
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const { items, total } = query.data;
  if (items.length === 0 && !text) return <p className="empty">{m.bank.booksNone}</p>;
  return (
    <>
      <p className="quiet">{m.bank.booksHelp}</p>
      <Search label={m.bank.searchBooks} value={text} change={setText} />
      {match.isError && <Failure error={match.error} />}
      {items.length === 0 && <p className="quiet">{m.bank.nothing}</p>}
      <ul className="bank-lines">
        {items.map((item) => (
          <li key={item.id}>
            <Movement on={item.on} amount={item.amount} text={item.text} who={item.who} reference={item.reference} />
            <div className="answer">
              {item.cancels_with && (
                <div className="fit">
                  <span>{m.bank.takesBack}</span>
                  {mayPrepare && (
                    <Button
                      busy={match.isPending}
                      onClick={() => match.mutate([{ line_ids: [], item_ids: [item.id, item.cancels_with!] }])}
                    >
                      {m.bank.setAside}
                    </Button>
                  )}
                </div>
              )}
              {item.payment_id ? (
                <Link to="/s/$societyId/receipts/payments/$paymentId" params={{ societyId, paymentId: item.payment_id }}>
                  {item.number ?? m.bank.look}
                </Link>
              ) : (
                item.entry_id && (
                  <Link to="/s/$societyId/entries/$entryId" params={{ societyId, entryId: item.entry_id }}>
                    {item.number ?? m.bank.look}
                  </Link>
                )
              )}
            </div>
          </li>
        ))}
      </ul>
      {total > items.length && <p className="quiet">{m.bank.moreItems(items.length, total)}</p>}
    </>
  );
}

/** What is explained, with what belongs to it. */
export function Matched({ accountId }: { accountId: string }) {
  const mayPrepare = useMay("payments.reconciliation.prepare");
  const [text, setText] = useState("");
  const query = useLines(accountId, "matched", useDeferredValue(text.trim()));
  const undo = useChange<unknown, string>(
    (match_id) => (api, path) => api.POST(`${S}/bank-matches/{match_id}/undo`, { params: { path: { ...path, match_id } } }),
  );
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const lines = query.rows ?? [];
  return (
    <>
      <Search label={m.bank.search} value={text} change={setText} />
      {undo.isError && <Failure error={undo.error} />}
      {lines.length === 0 && <p className="quiet">{text ? m.bank.nothing : m.bank.matchedNone}</p>}
      <ul className="bank-lines">
        {lines.map((line) => {
          const match = line.match!;
          const others = match.lines.filter((one) => one.id !== line.id);
          return (
            <li key={line.id}>
              <Movement on={line.on} amount={line.amount} text={line.description} reference={line.reference} />
              <div className="answer">
                {match.items.map((item) => (
                  <Movement key={item.id} on={item.on} amount={item.amount} text={item.text} who={item.who} reference={item.number} />
                ))}
                {others.length > 0 && (
                  <p className="quiet">
                    {match.items.length ? m.bank.together : m.bank.cancelsOut}{" "}
                    {others.map((one) => `${one.description}, ${moved(one.amount)}`).join("; ")}
                  </p>
                )}
                <span className="row-actions">
                  {match.locked ? <Badge tone="good">{m.bank.locked}</Badge> : <Badge tone="plain">{m.bank.matchedHow[match.how]}</Badge>}
                  {mayPrepare && !match.locked && (
                    <button
                      type="button"
                      className="as-link"
                      aria-label={m.bank.undoLine(`${line.description}, ${moved(line.amount)}`)}
                      disabled={undo.isPending}
                      onClick={() => undo.mutate(match.id)}
                    >
                      {m.bank.undo}
                    </button>
                  )}
                </span>
              </div>
            </li>
          );
        })}
      </ul>
      {query.hasNextPage && (
        <Button busy={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
    </>
  );
}
