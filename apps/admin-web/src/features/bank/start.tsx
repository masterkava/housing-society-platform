import type { Schemas } from "@hsp/api-client";
import { fieldErrors, formatDay, formatMoney, isNothing } from "@hsp/domain";
import { Button, Failure, Loading } from "@hsp/ui-web";
import { Link, useNavigate } from "@tanstack/react-router";
import { useState } from "react";

import { S, useChange, useRead, useSocietyId } from "../../app/api";
import { FormErrors, Pick, required, Text } from "../../app/form";
import { m } from "../../i18n";
import { typedAmount } from "../books/shared";
import { Movement, useBankAccount } from "./shared";

type Input = Schemas["BankStartInput"];

export function BankStartPage({ accountId }: { accountId: string }) {
  const societyId = useSocietyId();
  const navigate = useNavigate();
  const params = { societyId, accountId };
  const account = useBankAccount(accountId);
  const [waiting, setWaiting] = useState<string[]>([]);
  const [rows, setRows] = useState<number[]>([]);
  // What the figures below are about. Typing changes nothing until somebody asks.
  const [carried, setCarried] = useState<Input["carried"]>([]);
  const body = { waiting, carried };
  const query = useRead(["bank", "start", accountId, body], (api, path) =>
    api.POST(`${S}/bank-accounts/{account_id}/start-check`, { params: { path: { ...path, account_id: accountId } }, body }),
    account.data?.started === false,
  );
  const save = useChange<unknown, Input>(
    (input) => (api, path) =>
      api.POST(`${S}/bank-accounts/{account_id}/start`, { params: { path: { ...path, account_id: accountId } }, body: input }),
    () => void navigate({ to: "/s/$societyId/bank/$accountId", params }),
  );
  // The figures of the last answer stay while the next one is on its way.
  const [last, setLast] = useState(query.data);
  if (query.data && query.data !== last) setLast(query.data);
  const found = query.data ?? last;
  if (!found && account.data && account.data.started !== false) return <p className="empty">{m.bankStart.known}</p>;
  const failure = query.error ?? account.error;
  if (!found) return failure ? <Failure error={failure} /> : <Loading />;
  const read = (values: FormData): Input["carried"] =>
    rows.map((row) => ({
      on: required(values, `on.${row}`),
      amount: `${required(values, `direction.${row}`) === "out" ? "-" : ""}${typedAmount(required(values, `amount.${row}`))}`,
      description: required(values, `text.${row}`),
      reference: required(values, `number.${row}`) || null,
    }));
  const equal = isNothing(found.difference) && !query.isFetching;
  return (
    <>
      <Link to="/s/$societyId/bank/$accountId" params={params} className="back">
        {account.data?.name ?? m.bank.title}
      </Link>
      <h1>{m.bankStart.title}</h1>
      <p className="lead">{m.bankStart.lead(formatDay(found.on))}</p>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          const typed = read(new FormData(event.currentTarget));
          if (equal && JSON.stringify(typed) === JSON.stringify(carried)) save.mutate(body);
          else setCarried(typed);
        }}
      >
        <section className="panel">
          <h2>{m.bankStart.tick}</h2>
          <p className="quiet">{m.bankStart.tickHelp}</p>
          {found.items.length === 0 && <p>{m.bankStart.noItems}</p>}
          <ul className="movements choosing">
            {found.items.map((item) => (
              <li key={item.id}>
                <label>
                  <input
                    type="checkbox"
                    checked={waiting.includes(item.id)}
                    onChange={(event) =>
                      setWaiting(event.target.checked ? [...waiting, item.id] : waiting.filter((one) => one !== item.id))
                    }
                  />
                  <Movement on={item.on} amount={item.amount} text={item.text} who={item.who} reference={item.reference} />
                </label>
              </li>
            ))}
          </ul>
        </section>
        <section className="panel">
          <h2>{m.bankStart.carried}</h2>
          <p className="quiet">{m.bankStart.carriedHelp}</p>
          <FormErrors value={fieldErrors(query.error ?? save.error)}>
            {rows.map((row, place) => (
              <fieldset className="person" key={row}>
                <legend>{m.bankStart.entry(place + 1)}</legend>
                <Pick name={`direction.${row}`} label={m.bankStart.direction} options={m.bankStart.directions} />
                <Text name={`on.${row}`} label={m.bankStart.on} type="date" required max={found.on} />
                <Text name={`amount.${row}`} label={m.bankStart.amount} inputMode="decimal" required maxLength={20} />
                <Text name={`number.${row}`} label={m.bankStart.number} maxLength={40} />
                <Text name={`text.${row}`} label={m.bankStart.text} required maxLength={200} />
                <Button onClick={() => setRows(rows.filter((one) => one !== row))}>{m.common.remove}</Button>
              </fieldset>
            ))}
          </FormErrors>
          <Button onClick={() => setRows([...rows, Math.max(0, ...rows) + 1])}>{m.bankStart.addCarried}</Button>
        </section>
        <section className="totals" aria-live="polite">
          <dl className="counts">
            {(
              [
                [m.bankStart.books, found.book_balance],
                [m.bankStart.waiting, found.on_the_way],
                [m.bankStart.bank, found.bank_balance],
                [m.bankStart.difference, found.difference],
              ] as const
            ).map(([name, amount]) => (
              <div key={name}>
                <dt>{name}</dt>
                <dd>{formatMoney(amount)}</dd>
              </div>
            ))}
          </dl>
          <p className={isNothing(found.difference) ? "notice good" : "notice warn"}>
            {isNothing(found.difference) ? m.bankStart.equal : m.bankStart.differs(formatMoney(found.difference.replace("-", "")))}
          </p>
          {(query.error ?? save.error) && <Failure error={(query.error ?? save.error)!} />}
          <div className="actions">
            {rows.length + carried.length > 0 && (
              <Button busy={query.isFetching} onClick={(event) => setCarried(read(new FormData(event.currentTarget.form!)))}>
                {m.bankStart.check}
              </Button>
            )}
            <Button type="submit" look="main" busy={save.isPending} disabled={!equal}>
              {m.bankStart.save}
            </Button>
          </div>
        </section>
      </form>
    </>
  );
}
