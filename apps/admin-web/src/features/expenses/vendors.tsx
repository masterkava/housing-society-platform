import type { Schemas } from "@hsp/api-client";
import { formatMoney, isNothing } from "@hsp/domain";
import { Badge, Button, Failure, Loading } from "@hsp/ui-web";
import { Link, useNavigate } from "@tanstack/react-router";
import { useDeferredValue, useState } from "react";

import { S, useMay, useRead, useSocietyId } from "../../app/api";
import { entry, FormDialog, Pick, ReasonDialog, required, Text } from "../../app/form";
import { m } from "../../i18n";
import { Facts, Figure } from "../books/shared";
import { type Person, PersonPicker } from "../person-picker";
import { BillTable } from "./bills";
import { type Choices, ruleOptions, useChoices, useKeyFor, useVendors, type Vendor } from "./shared";

export function VendorsPage() {
  const societyId = useSocietyId();
  const navigate = useNavigate();
  const mayManage = useMay("expenses.vendor.manage");
  const vendors = useVendors();
  const choices = useChoices();
  const [text, setText] = useState("");
  const [adding, setAdding] = useState(false);
  const q = useDeferredValue(text.trim().toLowerCase());
  const shown = vendors.data?.items.filter((one) => one.name.toLowerCase().includes(q));
  return (
    <>
      <div className="page-head">
        <h1>{m.vendors.title}</h1>
        {mayManage && (
          <Button look="main" onClick={() => setAdding(true)}>
            {m.vendors.add}
          </Button>
        )}
      </div>
      <p className="lead">{m.vendors.lead}</p>
      <input
        type="search"
        className="search"
        aria-label={m.vendors.search}
        placeholder={m.vendors.search}
        value={text}
        maxLength={60}
        onChange={(event) => setText(event.target.value)}
      />
      {vendors.isError && <Failure error={vendors.error} />}
      {vendors.isPending && <Loading />}
      {shown?.length === 0 && <p className="quiet">{m.vendors.none}</p>}
      {shown && shown.length > 0 && (
        <div className="scroll">
          <table className="figures-table">
            <thead>
              <tr>
                <th scope="col">{m.vendors.name}</th>
                <th scope="col" className="figure">
                  {m.vendors.owed}
                </th>
                <th scope="col" className="figure">
                  {m.vendors.heldBack}
                </th>
                <th scope="col" className="figure">
                  {m.vendors.advance}
                </th>
              </tr>
            </thead>
            <tbody>
              {shown.map((one) => (
                <tr key={one.id}>
                  <th scope="row">
                    <Link to="/s/$societyId/vendors/$vendorId" params={{ societyId, vendorId: one.id }}>
                      {one.name}
                    </Link>{" "}
                    {!one.active && <Badge tone="plain">{m.vendors.retired}</Badge>}
                  </th>
                  <Figure of={one.owed} blank />
                  <Figure of={one.held_back} blank />
                  <Figure of={one.advance} blank />
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {adding && choices.data && (
        <VendorDialog
          choices={choices.data}
          close={() => setAdding(false)}
          done={(saved) => void navigate({ to: "/s/$societyId/vendors/$vendorId", params: { societyId, vendorId: saved.id } })}
        />
      )}
    </>
  );
}

function VendorDialog(props: { vendor?: Vendor; choices: Choices; close: () => void; done?: (saved: Vendor) => void }) {
  const { vendor } = props;
  const [person, setPerson] = useState<Person | null>(null);
  const [known, setKnown] = useState(false);
  const mayPick = useMay("people.party.read");
  const keyFor = useKeyFor();
  const read = (values: FormData) => ({
    kind: required(values, "kind") as Vendor["kind"],
    individual: values.get("individual") === "on",
    gstin: entry(values, "gstin"),
    pan: entry(values, "pan"),
    tds_rule: entry(values, "tds_rule"),
    payment_days: Number(required(values, "payment_days")),
  });
  return (
    <FormDialog<Vendor>
      title={vendor ? vendor.name : m.vendors.add}
      close={props.close}
      {...(props.done ? { done: props.done } : {})}
      send={(values) => (api, path) => {
        if (vendor)
          return api.PUT(`${S}/vendors/{vendor_id}`, {
            params: { path: { ...path, vendor_id: vendor.id } },
            body: { ...read(values), version: vendor.version, active: values.get("active") === "on", keep_pan: true },
          });
        const body = { ...read(values), ...(known ? { party_id: person?.id ?? null } : { name: entry(values, "name") }) };
        return api.POST(`${S}/vendors`, { params: { path, header: keyFor(body) }, body });
      }}
    >
      {!vendor && (
        <>
          {known ? (
            <PersonPicker label={m.vendors.fromRegister} name="party_id" value={person} choose={setPerson} />
          ) : (
            <Text name="name" label={m.vendors.name} required maxLength={100} autoFocus />
          )}
          {mayPick && (
            <label className="tick">
              <input type="checkbox" checked={known} onChange={(event) => setKnown(event.target.checked)} />
              {m.vendors.fromRegister}
            </label>
          )}
        </>
      )}
      <Pick name="kind" label={m.vendors.kind} options={m.vendors.kinds} defaultValue={vendor?.kind ?? "business"} />
      <label className="tick">
        <input type="checkbox" name="individual" defaultChecked={vendor?.individual} />
        <span>
          {m.vendors.individual} <span className="quiet under">{m.vendors.individualHelp}</span>
        </span>
      </label>
      <div className="pair roomy">
        <Text name="gstin" label={m.vendors.gstin} maxLength={20} defaultValue={vendor?.gstin ?? ""} autoComplete="off" />
        <Text
          name="pan"
          label={m.vendors.pan}
          maxLength={12}
          autoComplete="off"
          help={vendor?.pan_end ? m.vendors.panKept(vendor.pan_end) : m.vendors.panHelp}
        />
      </div>
      <Pick name="tds_rule" label={m.vendors.tdsRule} options={ruleOptions(props.choices)} defaultValue={vendor?.tds_rule ?? ""} />
      <Text name="payment_days" label={m.vendors.days} type="number" min={0} max={365} required defaultValue={vendor?.payment_days ?? 15} />
      {vendor && (
        <label className="tick">
          <input type="checkbox" name="active" defaultChecked={vendor.active} />
          {m.vendors.active}
        </label>
      )}
    </FormDialog>
  );
}

export function VendorPage({ vendorId }: { vendorId: string }) {
  const societyId = useSocietyId();
  const mayManage = useMay("expenses.vendor.manage");
  const mayPay = useMay("expenses.payment.prepare");
  const choices = useChoices();
  const [changing, setChanging] = useState(false);
  const query = useRead(["expenses", "vendor", vendorId], (api, path) =>
    api.GET(`${S}/vendors/{vendor_id}`, { params: { path: { ...path, vendor_id: vendorId } } }),
  );
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const vendor = query.data;
  return (
    <>
      <Link to="/s/$societyId/vendors" params={{ societyId }} className="back">
        {m.vendors.title}
      </Link>
      <div className="page-head">
        <h1>{vendor.name}</h1>
        {!vendor.active && <Badge tone="plain">{m.vendors.retired}</Badge>}
        {mayManage && <Button onClick={() => setChanging(true)}>{m.vendors.change}</Button>}
      </div>
      <dl className="counts">
        <div>
          <dt>{m.vendors.owed}</dt>
          <dd>{formatMoney(vendor.owed)}</dd>
        </div>
        {!isNothing(vendor.held_back) && (
          <div>
            <dt>{m.vendors.heldBack}</dt>
            <dd>{formatMoney(vendor.held_back)}</dd>
          </div>
        )}
        {!isNothing(vendor.advance) && (
          <div>
            <dt>{m.vendors.advance}</dt>
            <dd>{formatMoney(vendor.advance)}</dd>
          </div>
        )}
      </dl>
      <section className="panel spaced">
        <Facts
          items={[
            [m.vendors.kind, m.vendors.kinds[vendor.kind]],
            [m.vendors.gstin, vendor.gstin],
            [m.vendors.pan, vendor.pan_end && `••••••${vendor.pan_end}`],
            [m.vendors.tdsRule, choices.data?.tds_rules.find((rule) => rule.key === vendor.tds_rule)?.name],
            [m.vendors.days, m.vendors.daysOf(vendor.payment_days)],
          ]}
        />
      </section>
      <Bank vendorId={vendorId} />
      <div className="page-head">
        <h2>{m.vendors.bills}</h2>
        {mayPay && !(isNothing(vendor.owed) && isNothing(vendor.held_back)) && (
          <Link className="button main" to="/s/$societyId/vendor-payments/new" params={{ societyId }} search={{ vendor: vendorId }}>
            {m.vendorBills.pay}
          </Link>
        )}
      </div>
      <BillTable vendorId={vendorId} />
      {changing && choices.data && (
        <VendorDialog vendor={vendor} choices={choices.data} close={() => setChanging(false)} />
      )}
    </>
  );
}

type BankState = Schemas["BankState"];

function Bank({ vendorId }: { vendorId: string }) {
  const params = { path: { society_id: useSocietyId(), vendor_id: vendorId } };
  const mayManage = useMay("expenses.vendor.manage");
  const mayApprove = useMay("expenses.bank.approve");
  const [step, setStep] = useState<"add" | "confirm" | "refuse" | null>(null);
  const query = useRead(["expenses", "bank", vendorId], (api) => api.GET(`${S}/vendors/{vendor_id}/bank-details`, { params }));
  if (query.isError) return <Failure error={query.error} />;
  if (!query.data) return <Loading />;
  const { approved, proposed } = query.data;
  const facts = (bank: Schemas["BankView"]) => (
    <Facts
      items={[
        [m.vendors.holder, bank.holder],
        [m.vendors.account, bank.account],
        [m.vendors.ifsc, bank.ifsc],
      ]}
    />
  );
  const close = () => setStep(null);
  const decide = proposed && { path: { society_id: params.path.society_id, bank_id: proposed.id } };
  return (
    <section className="panel">
      <div className="page-head">
        <h2>{m.vendors.bank}</h2>
        {mayManage && !proposed && (
          <Button onClick={() => setStep("add")}>{approved ? m.vendors.bankChange : m.vendors.bankAdd}</Button>
        )}
      </div>
      {!approved && !proposed && <p className="quiet">{m.vendors.bankNone}</p>}
      {approved && (
        <>
          {facts(approved)}
          {approved.confirmed_how && <p className="quiet spaced">{m.vendors.confirmed(approved.confirmed_how)}</p>}
        </>
      )}
      {proposed && (
        <div className={approved ? "spaced" : ""}>
          <p className="notice warn">
            <strong>{m.vendors.proposed}</strong>. {m.vendors.proposedHelp}
          </p>
          {facts(proposed)}
          {mayApprove && !proposed.proposed_by_me && (
            <div className="actions">
              <Button look="main" onClick={() => setStep("confirm")}>
                {m.vendors.confirm}
              </Button>
              <Button onClick={() => setStep("refuse")}>{m.vendors.refuse}</Button>
            </div>
          )}
        </div>
      )}
      {step === "add" && (
        <FormDialog<BankState>
          title={m.vendors.bankAdd}
          close={close}
          send={(values) => (api) =>
            api.POST(`${S}/vendors/{vendor_id}/bank-details`, {
              params,
              body: { holder: required(values, "holder"), account: required(values, "account"), ifsc: required(values, "ifsc") },
            })
          }
        >
          <p>{m.vendors.proposedHelp}</p>
          <Text name="holder" label={m.vendors.holder} required maxLength={100} autoComplete="off" />
          <Text name="account" label={m.vendors.account} required maxLength={24} autoComplete="off" inputMode="numeric" />
          <Text name="ifsc" label={m.vendors.ifsc} required maxLength={12} autoComplete="off" />
        </FormDialog>
      )}
      {step === "confirm" && decide && (
        <FormDialog<BankState>
          title={m.vendors.confirm}
          submit={m.vendors.confirm}
          close={close}
          send={(values) => (api) =>
            api.POST(`${S}/vendor-bank-details/{bank_id}/approve`, { params: decide, body: { how: required(values, "how") } })
          }
        >
          <p>{m.vendors.confirmHelp}</p>
          <Text name="how" label={m.vendors.how} required minLength={3} maxLength={500} />
        </FormDialog>
      )}
      {step === "refuse" && decide && (
        <ReasonDialog<BankState>
          title={m.vendors.refuse}
          submit={m.vendors.refuse}
          close={close}
          send={(reason) => (api) => api.POST(`${S}/vendor-bank-details/{bank_id}/refuse`, { params: decide, body: { reason } })}
        />
      )}
    </section>
  );
}
