import type { Schemas } from "@hsp/api-client";
import { formatDay, today } from "@hsp/domain";
import { Button, Failure, Loading } from "@hsp/ui-web";
import { Link } from "@tanstack/react-router";
import { type ReactNode, useState } from "react";

import { S, useMySocieties, useRead, useSocietyId } from "../app/api";
import { required, Text } from "../app/form";
import { m } from "../i18n";
import { useProfile } from "./queries";

const FORMS = ["i", "j"] as const;
type Form = (typeof FORMS)[number];

export const formSearch = (search: Record<string, unknown>): { form?: Form } =>
  FORMS.includes(search.form as Form) ? { form: search.form as Form } : {};

/** The two registers that a cooperative society shows to its auditor and the registrar. */
export function MemberRegistersPage({ form = "i" }: { form?: Form | undefined }) {
  const params = { societyId: useSocietyId() };
  return (
    <>
      <div className="page-head">
        <h1 className="no-print">{m.forms.title}</h1>
        <Button onClick={() => window.print()}>{m.ledger.print}</Button>
      </div>
      <nav className="tabs" aria-label={m.forms.title}>
        {FORMS.map((one) => (
          <Link
            key={one}
            to="/s/$societyId/member-registers"
            params={params}
            search={{ form: one }}
            aria-current={one === form ? "page" : undefined}
          >
            {m.forms.name[one]}
          </Link>
        ))}
      </nav>
      <p className="quiet no-print">{m.forms.help[form]}</p>
      {form === "i" ? <Register /> : <List />}
    </>
  );
}

function Sheet({ form, day, children }: { form: Form; day: string; children: ReactNode }) {
  const societyId = useSocietyId();
  const details = useProfile().data?.details;
  const name = useMySocieties().data?.items.find((society) => society.society_id === societyId)?.name;
  return (
    <article className="statement">
      <header>
        <p>{details?.legal_name ?? name}</p>
        {details && (
          <p className="quiet">
            {[details.registration_number && m.forms.registered(details.registration_number), details.address, details.pin_code]
              .filter(Boolean)
              .join(", ")}
          </p>
        )}
        <h2>{m.forms.name[form]}</h2>
        <p>{m.reports.on(formatDay(day))}</p>
      </header>
      {children}
    </article>
  );
}

const ByHand = () => <span className="by-hand" role="img" aria-label={m.forms.byHand} />;

function Register() {
  const query = useRead(["register", "form-i"], (api, path) => api.GET(`${S}/member-register`, { params: { path } }));
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} />;
  return (
    <Sheet form="i" day={today()}>
      {query.data.items.length === 0 && <p>{m.registers.noMembers}</p>}
      {query.data.items.map((member) => (
        <Folio key={member.id} member={member} />
      ))}
    </Sheet>
  );
}

function Folio({ member }: { member: Schemas["RegisteredMember"] }) {
  const facts: [string, ReactNode][] = [
    [m.forms.flat, member.unit_label],
    [m.members.class, m.memberClass[member.member_class]],
    [m.forms.admitted, member.since ? formatDay(member.since) : <ByHand />],
    [m.forms.entranceFee, <ByHand key="fee" />],
    [m.forms.occupation, <ByHand key="occupation" />],
    [m.forms.age, <ByHand key="age" />],
    [m.forms.address, <ByHand key="address" />],
    [m.forms.nominee, <ByHand key="nominee" />],
    [m.forms.nominated, <ByHand key="nominated" />],
    ...(member.until
      ? ([
          [m.forms.ceased, formatDay(member.until)],
          [m.common.reason, member.end_reason],
        ] as [string, ReactNode][])
      : []),
  ];
  return (
    <section className="folio">
      <h3>
        {member.register_number}. {member.party.display_name}
      </h3>
      <dl>
        {facts.map(([name, value]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      {member.certificates.length === 0 && <p className="quiet">{m.forms.noShares}</p>}
      {member.certificates.length > 0 && (
        <div className="scroll">
          <table className="figures-table close">
            <thead>
              <tr>
                {m.forms.shares.map((name, place) => (
                  <th key={name} scope="col" className={place === 2 ? "figure" : undefined}>
                    {name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {member.certificates.map((row) => (
                <tr key={row.id}>
                  <td className="nowrap">{row.since ? formatDay(row.since) : <ByHand />}</td>
                  <th scope="row">{row.number}</th>
                  <td className="figure">{row.shares}</td>
                  <td className="nowrap">
                    {row.first_share !== null && row.last_share !== null && m.forms.fromTo(row.first_share, row.last_share)}
                  </td>
                  <td>{row.holders.map((holder) => holder.display_name).join(", ")}</td>
                  <td>
                    <ByHand />
                  </td>
                  <td>
                    {row.until && [row.ended_as && m.members.ended[row.ended_as], formatDay(row.until)].filter(Boolean).join(", ")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function List() {
  const [asOf, setAsOf] = useState(today());
  const query = useRead(["register", "form-j", asOf], (api, path) =>
    api.GET(`${S}/member-list`, { params: { path, query: { as_of: asOf } } }),
  );
  return (
    <>
      <form
        className="range"
        onSubmit={(event) => {
          event.preventDefault();
          setAsOf(required(new FormData(event.currentTarget), "as_of"));
        }}
      >
        <Text name="as_of" label={m.ledger.asOf} type="date" required defaultValue={asOf} />
        <Button type="submit">{m.ledger.show}</Button>
      </form>
      {query.isPending && <Loading />}
      {query.isError && <Failure error={query.error} />}
      {query.data && (
        <Sheet form="j" day={query.data.as_of}>
          {query.data.items.length === 0 ? (
            <p>{m.registers.noMembers}</p>
          ) : (
            <div className="scroll">
              <table className="figures-table">
                <thead>
                  <tr>
                    {m.forms.list.map((name) => (
                      <th key={name} scope="col">
                        {name}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {query.data.items.map((row, place) => (
                    <tr key={row.id}>
                      <td>{place + 1}</td>
                      <th scope="row">{row.party.display_name}</th>
                      <td>{row.unit_label}</td>
                      <td>{m.memberClass[row.member_class]}</td>
                      <td>{row.register_number}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Sheet>
      )}
    </>
  );
}
