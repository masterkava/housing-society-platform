import type { Schemas } from "@hsp/api-client";
import { formatInstant, today } from "@hsp/domain";
import { Badge, Button, Failure, Loading } from "@hsp/ui-web";
import { useState } from "react";

import { S, useChange, useMay, usePages, useRead } from "../app/api";
import { entry, FormDialog, Pick, ReasonDialog, required, Text } from "../app/form";
import { m } from "../i18n";
import { asTree, placeOf, useNodes } from "./queries";

type Assignment = Schemas["ListedAssignment"];
type Role = Assignment["role"];

export function AccessPage() {
  const seesInvitations = useMay("access.invitation.read");
  const seesPeople = useMay("access.membership.read");
  const seesRoles = useMay("access.assignment.read");
  return (
    <>
      <h1>{m.access.title}</h1>
      <p className="lead">{m.access.intro}</p>
      {seesRoles && <Appointments />}
      {seesInvitations && <Invitations />}
      {seesPeople && <Members />}
    </>
  );
}

function Appointments() {
  const mayPropose = useMay("access.assignment.create");
  const mayDecide = useMay("access.assignment.approve");
  const mayEnd = useMay("access.assignment.cancel");
  const nodes = useNodes().data ?? [];
  const [step, setStep] = useState<{ row: Assignment; what: "approve" | "reject" | "end" } | "new" | null>(null);
  const list = usePages(["access", "assignments"], (cursor) => (api, path) =>
    api.GET(`${S}/role-assignments`, { params: { path, query: { limit: 100, ...(cursor ? { cursor } : {}) } } }),
  );
  const rows = (list.rows ?? []).filter((row) => row.status === "proposed" || row.status === "active");
  return (
    <section className="panel">
      <h2>{m.access.roles}</h2>
      <p className="quiet">{m.access.rolesHelp}</p>
      {list.isPending && <Loading />}
      {list.isError && <Failure error={list.error} retry={() => void list.refetch()} />}
      <ul className="rows">
        {rows.map((row) => (
          <li key={row.id}>
            <span>
              <strong>{row.display_name}</strong> {m.role[row.role]}
              {row.node_id && `, ${placeOf(nodes, row.node_id)}`}
            </span>
            <span className="row-actions">
              {row.status === "proposed" && <Badge tone="warn">{m.acting.status.proposed}</Badge>}
              {row.status === "proposed" && mayDecide && (
                <>
                  <Button onClick={() => setStep({ row, what: "approve" })}>{m.common.agree}</Button>
                  <Button onClick={() => setStep({ row, what: "reject" })}>{m.common.refuse}</Button>
                </>
              )}
              {mayEnd && (
                <Button
                  aria-label={`${m.common.end} ${row.display_name}, ${m.role[row.role]}`}
                  onClick={() => setStep({ row, what: "end" })}
                >
                  {m.common.end}
                </Button>
              )}
            </span>
            <span className="quiet">
              {row.reason}
              {row.valid_until && `. ${m.flat.until(formatInstant(row.valid_until))}`}
            </span>
          </li>
        ))}
      </ul>
      {list.hasNextPage && (
        <Button busy={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
      {mayPropose && <Button onClick={() => setStep("new")}>{m.access.give}</Button>}
      {step === "new" && <Appoint close={() => setStep(null)} />}
      {step !== null && typeof step === "object" && (
        <ReasonDialog
          title={`${step.row.display_name}, ${m.role[step.row.role]}`}
          submit={m.common[({ approve: "agree", reject: "refuse", end: "end" } as const)[step.what]]}
          close={() => setStep(null)}
          send={(reason) => (api, path) =>
            api.POST(`${S}/role-assignments/{assignment_id}/${step.what}`, {
              params: { path: { ...path, assignment_id: step.row.id } },
              body: { reason },
            })
          }
        />
      )}
    </section>
  );
}

function Appoint({ close }: { close: () => void }) {
  const nodes = useNodes().data ?? [];
  const roles = useRead(["access", "roles"], (api, path) => api.GET(`${S}/roles`, { params: { path } }));
  const people = usePages(["access", "memberships"], membershipPage);
  const [role, setRole] = useState<Role | "">("");
  const chosen = roles.data?.items.find((one) => one.role === role) ?? roles.data?.items[0];
  if (!roles.data || !people.rows) return <Loading />;
  return (
    <FormDialog
      title={m.access.give}
      submit={chosen?.approved_by.length ? m.common.propose : m.common.save}
      close={close}
      send={(values) => (api, path) =>
        api.POST(`${S}/role-assignments`, {
          params: { path },
          body: {
            membership_id: required(values, "membership_id"),
            role: chosen!.role,
            node_id: entry(values, "node"),
            valid_until: entry(values, "until") && `${required(values, "until")}T23:59:59+05:30`,
            reason: required(values, "reason"),
          },
        })
      }
    >
      <Pick
        name="membership_id"
        label={m.people.person}
        options={Object.fromEntries(people.rows.map((one) => [one.id, one.display_name]))}
      />
      {people.hasNextPage && <Button onClick={() => void people.fetchNextPage()}>{m.common.more}</Button>}
      <Pick
        name="role"
        label={m.access.role}
        options={Object.fromEntries(roles.data.items.map((one) => [one.role, m.role[one.role]]))}
        value={chosen?.role}
        onChange={(event) => setRole(event.target.value as Role)}
        help={
          chosen?.approved_by.length
            ? m.access.approvedBy(chosen.approved_by.map((one) => m.role[one].toLowerCase()).join(m.access.or))
            : undefined
        }
      />
      {chosen?.for_one_building && (
        <Pick
          name="node"
          label={m.access.where}
          options={{
            "": m.access.everywhere,
            ...Object.fromEntries(asTree(nodes).map(({ node }) => [node.id, placeOf(nodes, node.id)])),
          }}
        />
      )}
      <Text name="until" label={m.access.until} type="date" min={today()} help={m.access.untilHelp} />
      <Text name="reason" label={m.common.reason} required minLength={3} maxLength={500} />
    </FormDialog>
  );
}

function Invitations() {
  const mayInvite = useMay("access.invitation.create");
  const mayCancel = useMay("access.invitation.cancel");
  const [open, setOpen] = useState(false);
  const list = usePages(["access", "invitations"], (cursor) => (api, path) =>
    api.GET(`${S}/invitations`, { params: { path, query: { limit: 100, ...(cursor ? { cursor } : {}) } } }),
  );
  const cancel = useChange<unknown, string>((invitation_id) => (api, path) =>
    api.POST(`${S}/invitations/{invitation_id}/cancel`, { params: { path: { ...path, invitation_id } } }),
  );
  const error = list.error ?? cancel.error;
  return (
    <section className="panel">
      <h2>{m.access.invitations}</h2>
      <p className="quiet">{m.access.invitationsHelp}</p>
      {error && <Failure error={error} />}
      <ul className="rows">
        {list.rows?.map((row) => (
          <li key={row.id}>
            <span>
              <strong>{row.display_name}</strong> {row.contact_hint}
            </span>
            <span className="row-actions">
              {mayCancel && (
                <Button aria-label={m.access.cancelOne(row.display_name)} onClick={() => cancel.mutate(row.id)}>
                  {m.access.takeBack}
                </Button>
              )}
            </span>
            <span className="quiet">{m.societies.until(formatInstant(row.expires_at))}</span>
          </li>
        ))}
      </ul>
      {list.rows?.length === 0 && <p>{m.access.noInvitations}</p>}
      {mayInvite && <Button onClick={() => setOpen(true)}>{m.access.invite}</Button>}
      {open && (
        <FormDialog
          title={m.access.invite}
          submit={m.people.invite}
          close={() => setOpen(false)}
          send={(values) => (api, path) => {
            const contact = required(values, "contact");
            return api.POST(`${S}/invitations`, {
              params: { path },
              body: {
                display_name: required(values, "display_name"),
                contact_kind: contact.includes("@") ? "email" : "phone",
                contact,
              },
            });
          }}
        >
          <p>{m.access.inviteHelp}</p>
          <Text name="display_name" label={m.people.name} required minLength={2} maxLength={120} autoFocus />
          <Text name="contact" label={m.signIn.contact} required />
        </FormDialog>
      )}
    </section>
  );
}

const membershipPage =
  (cursor: string | undefined) =>
  (api: Parameters<ReturnType<Parameters<typeof usePages<Schemas["MembershipView"]>>[1]>>[0], path: { society_id: string }) =>
    api.GET(`${S}/memberships`, { params: { path, query: { limit: 100, ...(cursor ? { cursor } : {}) } } });

function Members() {
  const mayEnd = useMay("access.membership.cancel");
  const [row, setRow] = useState<Schemas["MembershipView"] | null>(null);
  const list = usePages(["access", "memberships"], membershipPage);
  return (
    <section className="panel">
      <h2>{m.access.people}</h2>
      <p className="quiet">{m.access.peopleHelp}</p>
      {list.isError && <Failure error={list.error} retry={() => void list.refetch()} />}
      <ul className="rows">
        {list.rows?.map((one) => (
          <li key={one.id}>
            <strong>{one.display_name}</strong>
            <span className="row-actions">
              {mayEnd && (
                <Button aria-label={m.access.endOne(one.display_name)} onClick={() => setRow(one)}>
                  {m.access.endAccess}
                </Button>
              )}
            </span>
            <span className="quiet">{m.flat.since(formatInstant(one.started_at))}</span>
          </li>
        ))}
      </ul>
      {list.hasNextPage && (
        <Button busy={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
      {row && (
        <ReasonDialog
          title={m.access.endOne(row.display_name)}
          help={m.access.endHelp}
          submit={m.access.endAccess}
          look="danger"
          close={() => setRow(null)}
          send={(reason) => (api, path) =>
            api.POST(`${S}/memberships/{membership_id}/end`, {
              params: { path: { ...path, membership_id: row.id } },
              body: { reason },
            })
          }
        />
      )}
    </section>
  );
}
