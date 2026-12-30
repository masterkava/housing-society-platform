import type { Schemas } from "@hsp/api-client";
import { formatDay, formatMoney, result } from "@hsp/domain";
import { Badge, Button, Failure, Loading } from "@hsp/ui-web";
import { useMutation } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { type ComponentProps, useState } from "react";

import { S, showFile, typeOf, useApi, useMay, usePages, useRead, useSocietyId } from "../app/api";
import { Area, entry, FormDialog, Pick, ReasonDialog, required, Text } from "../app/form";
import { m } from "../i18n";
import { Facts, typedAmount } from "./books/shared";
import { useKeyFor } from "./expenses/shared";
import { FilePicker, type PickedFile } from "./file-picker";

type Contract = Schemas["ContractView"];
type Show = keyof typeof m.contracts.show;

export const contractSearch = (search: Record<string, unknown>): { show?: Show } =>
  search.show === "past" ? { show: "past" } : {};

const TONES: Record<Contract["state"], ComponentProps<typeof Badge>["tone"]> = {
  upcoming: "blue",
  running: "good",
  ending: "warn",
  lapsed: "bad",
  renewed: "plain",
  closed: "plain",
};

const useContracts = (show: Show) =>
  usePages(["contracts", show], (cursor) => (api, path) =>
    api.GET(`${S}/maintenance-contracts`, { params: { path, query: { show, ...(cursor ? { cursor } : {}) } } }),
  );

export function ContractsPage({ show = "current" }: { show?: Show | undefined }) {
  const societyId = useSocietyId();
  const navigate = useNavigate();
  const mayManage = useMay("assets.contract.manage");
  const [adding, setAdding] = useState(false);
  const list = useContracts(show);
  const params = { societyId };
  return (
    <>
      <div className="page-head">
        <h1>{m.contracts.title}</h1>
        {mayManage && (
          <Button look="main" onClick={() => setAdding(true)}>
            {m.contracts.add}
          </Button>
        )}
      </div>
      <p className="lead">{m.contracts.lead}</p>
      <nav className="tabs" aria-label={m.contracts.title}>
        {(Object.keys(m.contracts.show) as Show[]).map((one) => (
          <Link
            key={one}
            to="/s/$societyId/contracts"
            params={params}
            search={one === "past" ? { show: one } : {}}
            className="tab"
            aria-current={one === show ? "page" : undefined}
          >
            {m.contracts.show[one]}
          </Link>
        ))}
      </nav>
      {list.isPending && <Loading />}
      {list.isError && <Failure error={list.error} retry={() => void list.refetch()} />}
      {list.rows?.length === 0 && (
        <div className="empty">
          <h2>{show === "current" ? m.contracts.none : m.contracts.nonePast}</h2>
          <p>{show === "current" ? m.contracts.noneHelp : m.contracts.nonePastHelp}</p>
        </div>
      )}
      {list.rows && list.rows.length > 0 && <Board rows={list.rows} />}
      {list.hasNextPage && (
        <Button busy={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
      {adding && (
        <ContractDialog
          close={() => setAdding(false)}
          done={({ id }) => void navigate({ to: "/s/$societyId/contracts/$contractId", params: { ...params, contractId: id } })}
        />
      )}
    </>
  );
}

const span = (one: Contract) => m.contracts.span(formatDay(one.starts_on), formatDay(one.ends_on));

function Board({ rows }: { rows: Contract[] }) {
  const societyId = useSocietyId();
  return (
    <ul className="board">
      {rows.map((row) => (
        <li key={row.id} className={BORDERS[row.state]}>
          <Link to="/s/$societyId/contracts/$contractId" params={{ societyId, contractId: row.id }}>
            <span className="quiet">{m.contracts.kinds[row.kind]}</span>
            <strong>{row.covers}</strong>
            <span className="quiet">
              {row.company_name}. {span(row)}
            </span>
          </Link>
          <span className="board-end">
            <State of={row} />
          </span>
        </li>
      ))}
    </ul>
  );
}

// The colours of the board of notices.
const BORDERS: Partial<Record<Contract["state"], string>> = {
  ending: "service",
  lapsed: "emergency",
  renewed: "past",
  closed: "past",
};

const State = ({ of }: { of: Contract }) => <Badge tone={TONES[of.state]}>{m.contracts.state[of.state]}</Badge>;

/** On the overview: what ends soon or has ended. The list begins with these. */
export function ContractsToWatch() {
  const rows = useContracts("current").rows?.filter((one) => one.state === "ending" || one.state === "lapsed");
  if (!rows?.length) return null;
  return (
    <section>
      <h2>{m.contracts.attention}</h2>
      <Board rows={rows} />
    </section>
  );
}

// One contract

export function ContractPage({ contractId }: { contractId: string }) {
  const societyId = useSocietyId();
  const navigate = useNavigate();
  const mayManage = useMay("assets.contract.manage");
  const [step, setStep] = useState<"change" | "renew" | "close" | null>(null);
  const query = useRead(["contracts", "one", contractId], (api, path) =>
    api.GET(`${S}/maintenance-contracts/{contract_id}`, { params: { path: { ...path, contract_id: contractId } } }),
  );
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const one = query.data;
  const open = mayManage && one.state !== "closed";
  const needed = one.state === "ending" || one.state === "lapsed";
  const close = () => setStep(null);
  const other = (id: string, text: string) => (
    <Link to="/s/$societyId/contracts/$contractId" params={{ societyId, contractId: id }}>
      {text}
    </Link>
  );
  return (
    <>
      <p className="back">
        <Link
          to="/s/$societyId/contracts"
          params={{ societyId }}
          search={one.state === "closed" || one.state === "renewed" ? { show: "past" } : {}}
        >
          {m.contracts.title}
        </Link>
      </p>
      <div className="page-head">
        <h1>{one.covers}</h1>
        <State of={one} />
      </div>
      {needed && (
        <p className={one.state === "lapsed" ? "notice bad" : "notice warn"}>
          {(one.state === "lapsed" ? m.contracts.lapsed : m.contracts.ending)(formatDay(one.ends_on))}
        </p>
      )}
      {one.closed_at && (
        <p className="notice warn">{m.contracts.closed(formatDay(one.closed_at), one.close_reason ?? "")}</p>
      )}
      {open && (
        <div className="actions above">
          {!one.renewed_by && (
            <Button look={needed ? "main" : "plain"} onClick={() => setStep("renew")}>
              {m.contracts.renew}
            </Button>
          )}
          <Button onClick={() => setStep("change")}>{m.common.change}</Button>
          {!one.renewed_by && <Button onClick={() => setStep("close")}>{m.contracts.close}</Button>}
        </div>
      )}
      <section className="panel">
        <Facts
          items={[
            [m.contracts.kind, m.contracts.kinds[one.kind]],
            [m.contracts.company, one.company_name],
            [m.contracts.term, span(one)],
            [m.contracts.price, one.amount && formatMoney(one.amount)],
            [
              m.contracts.reminder,
              (one.state === "running" || one.state === "upcoming") &&
                !one.renewed_by &&
                m.contracts.remindOn(formatDay(one.remind_on)),
            ],
            [m.contracts.note, one.note],
            [m.contracts.before, one.renews_id && other(one.renews_id, m.contracts.before)],
            [m.contracts.after, one.renewed_by && other(one.renewed_by, m.contracts.after)],
          ]}
        />
        {one.file_name && <OpenPaper contract_id={one.id} name={one.file_name} />}
      </section>
      {step === "change" && <ContractDialog contract={one} close={close} />}
      {step === "renew" && (
        <ContractDialog
          contract={one}
          renew
          close={close}
          done={({ id }) => void navigate({ to: "/s/$societyId/contracts/$contractId", params: { societyId, contractId: id } })}
        />
      )}
      {step === "close" && (
        <ReasonDialog
          title={m.contracts.closeTitle}
          help={m.contracts.closeHelp}
          submit={m.contracts.close}
          look="danger"
          close={close}
          send={(reason) => (api, path) =>
            api.POST(`${S}/maintenance-contracts/{contract_id}/close`, {
              params: { path: { ...path, contract_id: one.id } },
              body: { reason },
            })
          }
        />
      )}
    </>
  );
}

function OpenPaper({ contract_id, name }: { contract_id: string; name: string }) {
  const api = useApi();
  const params = { path: { society_id: useSocietyId(), contract_id } };
  const open = useMutation({
    mutationFn: () =>
      showFile({ file_name: name, content_type: typeOf(name) }, () =>
        result(api.POST(`${S}/maintenance-contracts/{contract_id}/link`, { params })),
      ),
  });
  return (
    <p className="spaced">
      <Button busy={open.isPending} onClick={() => open.mutate()}>
        {m.contracts.openPaper(name)}
      </Button>
      {open.isError && <Failure error={open.error} />}
    </p>
  );
}

// Writing it down

/** Moves a day by whole years, or by days. It only fills in a form, and the person can change it. */
function moved(day: string, by: { days?: number; years?: number }): string {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCFullYear(date.getUTCFullYear() + (by.years ?? 0));
  date.setUTCDate(date.getUTCDate() + (by.days ?? 0));
  return date.toISOString().slice(0, 10);
}

/** For a new contract, for a change, and for the next term of one. */
function ContractDialog(props: { contract?: Contract; renew?: boolean; close: () => void; done?: (saved: Contract) => void }) {
  const { contract, renew = false } = props;
  const keyFor = useKeyFor();
  const vendors = useRead(["contracts", "vendors"], (api, path) =>
    api.GET(`${S}/maintenance-contract-vendors`, { params: { path } }),
  );
  const [vendor, setVendor] = useState(contract?.vendor_id ?? "");
  const [file, setFile] = useState<PickedFile | null>(
    contract?.file_id && !renew ? { id: contract.file_id, name: contract.file_name ?? "" } : null,
  );
  const first = contract && (renew ? moved(contract.ends_on, { days: 1 }) : contract.starts_on);
  const [from, setFrom] = useState(first ?? "");
  const [to, setTo] = useState(contract ? (renew ? moved(contract.ends_on, { years: 1 }) : contract.ends_on) : "");
  if (vendors.isPending) return null;
  // A vendor that was retired since stays with the contract it has.
  const known = new Map(vendors.data?.items.map((one) => [one.id, one.name]));
  if (contract?.vendor_id && !renew) known.set(contract.vendor_id, contract.company_name);
  const chosen = known.has(vendor) ? vendor : "";
  return (
    <FormDialog<Contract>
      title={renew ? m.contracts.renewTitle : contract ? contract.covers : m.contracts.add}
      submit={renew ? m.contracts.renew : m.common.save}
      wide
      close={props.close}
      {...(props.done ? { done: props.done } : {})}
      send={(values) => (api, path) => {
        const amount = entry(values, "amount");
        const body = {
          kind: required(values, "kind") as Contract["kind"],
          covers: required(values, "covers"),
          vendor_id: chosen || null,
          company: chosen ? null : entry(values, "company"),
          starts_on: from,
          ends_on: to,
          amount: amount && typedAmount(amount),
          note: entry(values, "note"),
          file_id: file?.id ?? null,
        };
        if (!contract) return api.POST(`${S}/maintenance-contracts`, { params: { path, header: keyFor(body) }, body });
        const one = { ...path, contract_id: contract.id };
        return renew
          ? api.POST(`${S}/maintenance-contracts/{contract_id}/renew`, { params: { path: one, header: keyFor(body) }, body })
          : api.PUT(`${S}/maintenance-contracts/{contract_id}`, { params: { path: one }, body: { ...body, version: contract.version } });
      }}
    >
      {renew && <p>{m.contracts.renewHelp}</p>}
      {vendors.isError && <Failure error={vendors.error} />}
      <Pick name="kind" label={m.contracts.kind} options={m.contracts.kinds} defaultValue={contract?.kind ?? "lift"} />
      <Text
        name="covers"
        label={m.contracts.covers}
        help={m.contracts.coversHelp}
        required
        minLength={2}
        defaultValue={contract?.covers}
      />
      {known.size > 0 && (
        <Pick
          name="vendor_id"
          label={m.contracts.vendor}
          options={{ "": m.contracts.typed, ...Object.fromEntries(known) }}
          value={chosen}
          onChange={(event) => setVendor(event.target.value)}
        />
      )}
      {!chosen && (
        <Text
          name="company"
          label={m.contracts.companyName}
          required
          minLength={2}
          maxLength={100}
          defaultValue={contract?.company_name}
          autoComplete="off"
        />
      )}
      <div className="pair roomy">
        <Text
          name="starts_on"
          label={m.contracts.from}
          type="date"
          required
          value={from}
          onChange={(event) => {
            const day = event.target.value;
            setFrom(day);
            // Most of them run for one year.
            if (day >= "2000" && !to) setTo(moved(day, { years: 1, days: -1 }));
          }}
        />
        <Text
          name="ends_on"
          label={m.contracts.to}
          type="date"
          required
          min={from}
          value={to}
          onChange={(event) => setTo(event.target.value)}
        />
      </div>
      <Text
        name="amount"
        label={m.contracts.amount}
        help={m.contracts.amountHelp}
        inputMode="decimal"
        defaultValue={renew ? "" : (contract?.amount ?? "")}
        autoComplete="off"
      />
      <Area name="note" label={m.contracts.note} help={m.contracts.noteHelp} defaultValue={contract?.note ?? ""} />
      <FilePicker words={m.contracts} file={file} change={setFile} />
    </FormDialog>
  );
}
