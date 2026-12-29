import type { Schemas } from "@hsp/api-client";
import { formatInstant } from "@hsp/domain";
import { Badge, Button, Failure, Loading } from "@hsp/ui-web";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { useMay, useSocietyId } from "../app/api";
import { S, usePages, useRead } from "../app/calls";
import { entry, FormDialog, Text } from "../app/form";
import { m } from "../i18n";

type Confirmation = Schemas["ConfirmationView"];

export function RegistersPage() {
  const societyId = useSocietyId();
  const mayImport = useMay("property.register.import");
  const seesMembers = useMay("property.member.read");
  return (
    <>
      <div className="page-head">
        <h1>{m.registers.title}</h1>
        {mayImport && (
          <Link className="button main" to="/s/$societyId/import" params={{ societyId }}>
            {m.import.open}
          </Link>
        )}
      </div>
      <Parts />
      {seesMembers && <MemberTable />}
    </>
  );
}

function Parts() {
  const mayConfirm = useMay("property.register.approve");
  const [part, setPart] = useState<Confirmation | null>(null);
  const query = useRead(["register", "confirmations"], (api, path) =>
    api.GET(`${S}/register-confirmations`, { params: { path } }),
  );
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  return (
    <section className="panel">
      <h2>{m.registers.parts}</h2>
      <p className="quiet">{m.registers.partsHelp}</p>
      <ul className="rows">
        {query.data.items.map((row) => (
          <li key={row.part}>
            <span>
              <strong>{m.registers.part[row.part]}</strong> {row.records_now}
            </span>
            <span className="row-actions">
              {row.confirmed_at === null ? (
                <Badge tone="warn">{m.registers.unconfirmed}</Badge>
              ) : row.records === row.records_now ? (
                <Badge tone="good">{m.registers.confirmed}</Badge>
              ) : (
                <Badge tone="warn">{m.registers.changed}</Badge>
              )}
              {mayConfirm && <Button onClick={() => setPart(row)}>{m.registers.confirm}</Button>}
            </span>
            {row.confirmed_at && (
              <span className="quiet">
                {m.registers.last(formatInstant(row.confirmed_at), row.records ?? 0)}
                {row.note && ` ${row.note}`}
              </span>
            )}
          </li>
        ))}
      </ul>
      {part && (
        <FormDialog
          title={m.registers.confirmTitle(m.registers.part[part.part])}
          submit={m.registers.confirm}
          close={() => setPart(null)}
          send={(values) => (api, path) =>
            api.POST(`${S}/register-confirmations`, {
              params: { path },
              body: { part: part.part, note: entry(values, "note") },
            })
          }
        >
          <p>{m.registers.confirmHelp(part.records_now)}</p>
          <Text name="note" label={m.registers.note} help={m.common.optional} />
        </FormDialog>
      )}
    </section>
  );
}

function MemberTable() {
  const societyId = useSocietyId();
  const list = usePages(["register", "members"], (cursor) => (api, path) =>
    api.GET(`${S}/member-records`, { params: { path, query: { limit: 100, ...(cursor ? { cursor } : {}) } } }),
  );
  if (list.isPending) return <Loading />;
  if (list.isError) return <Failure error={list.error} retry={() => void list.refetch()} />;
  return (
    <>
      <h2>{m.registers.members}</h2>
      {list.rows!.length === 0 && <p>{m.registers.noMembers}</p>}
      {list.rows!.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>{m.registers.number}</th>
              <th>{m.people.name}</th>
              <th>{m.members.class}</th>
              <th>{m.unitPicker.flat}</th>
              <th>{m.members.order}</th>
            </tr>
          </thead>
          <tbody>
            {list.rows!.map((row) => (
              <tr key={row.id}>
                <th data-label={m.registers.number}>{row.register_number}</th>
                <td>
                  <Link to="/s/$societyId/people/$partyId" params={{ societyId, partyId: row.party.id }}>
                    {row.party.display_name}
                  </Link>
                </td>
                <td>{m.memberClass[row.member_class]}</td>
                <td data-label={m.unitPicker.flat}>
                  <Link to="/s/$societyId/flats/$unitId" params={{ societyId, unitId: row.unit_id }}>
                    {row.unit_label}
                  </Link>
                </td>
                <td data-label={m.members.order}>{row.holder_order}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {list.hasNextPage && (
        <Button busy={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
    </>
  );
}
