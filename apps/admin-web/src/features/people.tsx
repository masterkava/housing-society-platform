import type { Schemas } from "@hsp/api-client";
import { formatDay, result, today } from "@hsp/domain";
import { Badge, Button, Failure, Loading } from "@hsp/ui-web";
import { useInfiniteQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { useDeferredValue, useState } from "react";

import { useApi, useMay, useSocietyId } from "../app/api";
import { S, useChange, useRead } from "../app/calls";
import { entry, FormDialog, Pick, ReasonDialog, required, Text } from "../app/form";
import { m } from "../i18n";
import { type Person, PersonPicker } from "./person-picker";
import { useFlatsOf } from "./queries";

type Party = Schemas["PartyView"];
type Contact = Schemas["ContactView"];

export function PeoplePage() {
  const api = useApi();
  const society_id = useSocietyId();
  const mayAdd = useMay("people.party.update");
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const q = useDeferredValue(text.trim());
  const list = useInfiniteQuery({
    queryKey: [society_id, "parties", "list", q],
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) =>
      result(
        api.GET(`${S}/parties`, {
          params: {
            path: { society_id },
            query: { limit: 50, ...(q ? { q } : {}), ...(pageParam ? { cursor: pageParam } : {}) },
          },
        }),
      ),
    getNextPageParam: (page) => page.next_cursor ?? undefined,
  });
  const people = list.data?.pages.flatMap((page) => page.items) ?? [];
  const flats = useFlatsOf(people);
  return (
    <>
      <div className="page-head">
        <h1>{m.people.title}</h1>
        {mayAdd && (
          <Button look="main" onClick={() => setOpen(true)}>
            {m.people.add}
          </Button>
        )}
      </div>
      <input
        type="search"
        className="search"
        aria-label={m.people.search}
        placeholder={m.people.search}
        value={text}
        onChange={(event) => setText(event.target.value)}
      />
      {list.isPending && <Loading />}
      {list.isError && <Failure error={list.error} retry={() => void list.refetch()} />}
      {list.data && people.length === 0 && (
        <div className="empty">
          <h2>{q ? m.people.nobody(q) : m.people.empty}</h2>
          {!q && <p>{m.people.emptyHelp}</p>}
        </div>
      )}
      <ul className="choices dense">
        {people.map((person) => (
          <li key={person.id}>
            <Link to="/s/$societyId/people/$partyId" params={{ societyId: society_id, partyId: person.id }}>
              <strong>{person.display_name}</strong>
              <span className="quiet">
                {[
                  person.kind === "organisation" && m.people.organisation,
                  ...(flats?.get(person.id)?.map((flat) => flat.label) ?? []),
                ]
                  .filter(Boolean)
                  .join(", ")}
              </span>
            </Link>
          </li>
        ))}
      </ul>
      {list.hasNextPage && (
        <Button busy={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
      {open && <AddPerson close={() => setOpen(false)} />}
    </>
  );
}

function AddPerson({ close }: { close: () => void }) {
  const navigate = useNavigate();
  const societyId = useSocietyId();
  return (
    <FormDialog<Party>
      title={m.people.add}
      submit={m.common.add}
      close={close}
      send={(values) => (api, path) =>
        api.POST(`${S}/parties`, {
          params: { path },
          body: {
            kind: required(values, "kind") as Party["kind"],
            display_name: required(values, "display_name"),
            contacts: (["phone", "email"] as const).flatMap((kind) => {
              const value = entry(values, `contact_${kind}`);
              return value ? [{ kind, value }] : [];
            }),
          },
        })
      }
      done={(saved) =>
        void navigate({ to: "/s/$societyId/people/$partyId", params: { societyId, partyId: saved.id } })
      }
    >
      <Text name="display_name" label={m.people.name} required minLength={2} maxLength={120} autoFocus />
      <Pick name="kind" label={m.flat.kind} options={{ person: m.people.person, organisation: m.people.organisation }} />
      <div className="pair">
        <Text name="contact_phone" label={m.people.phone} help={m.common.optional} type="tel" />
        <Text name="contact_email" label={m.people.email} help={m.common.optional} type="email" />
      </div>
      <p className="quiet">{m.people.adultsOnly}</p>
    </FormDialog>
  );
}

// One person

export function PersonPage({ partyId }: { partyId: string }) {
  const societyId = useSocietyId();
  const mayChange = useMay("people.party.update");
  const mayNote = useMay("people.document.record");
  const [open, setOpen] = useState<"edit" | "merge" | "contact" | "document" | null>(null);
  const query = useRead(["parties", partyId], (api, path) =>
    api.GET(`${S}/parties/{party_id}`, { params: { path: { ...path, party_id: partyId } } }),
  );
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const party = query.data;
  const close = () => setOpen(null);
  return (
    <>
      <Link to="/s/$societyId/people" params={{ societyId }} className="back">
        {m.people.title}
      </Link>
      <div className="page-head">
        <h1>{party.display_name}</h1>
        {mayChange && !party.merged_into && (
          <div className="actions">
            <Button onClick={() => setOpen("edit")}>{m.people.rename}</Button>
            <Button onClick={() => setOpen("merge")}>{m.people.merge}</Button>
          </div>
        )}
      </div>
      {party.merged_into && (
        <p className="notice warn">
          {m.people.merged}{" "}
          <Link to="/s/$societyId/people/$partyId" params={{ societyId, partyId: party.merged_into }}>
            {m.people.openOther}
          </Link>
        </p>
      )}
      <div className="columns">
        <div>
          <section className="panel">
            <h2>{m.people.contacts}</h2>
            <p>
              {party.signs_in ? (
                <Badge tone="good">{m.people.signsIn}</Badge>
              ) : (
                <Badge tone="plain">{m.people.noLogin}</Badge>
              )}
            </p>
            <ul className="rows">
              {party.contacts.map((contact) => (
                <ContactRow key={contact.id} contact={contact} party={party} />
              ))}
            </ul>
            {party.contacts.length === 0 && <p>{m.people.noContacts}</p>}
            {mayChange && !party.merged_into && (
              <Button onClick={() => setOpen("contact")}>{m.people.addContact}</Button>
            )}
          </section>
          <Representations party={party} />
        </div>
        <div>
        <Flats party={party} />
        <section className="panel">
          <h2>{m.people.documents}</h2>
          <p className="quiet">{m.people.documentsHelp}</p>
          <ul className="rows">
            {party.documents.map((row) => (
              <li key={`${row.kind}${row.last_four}`}>
                <span>{m.documentKind[row.kind]}</span>
                <strong>•••• {row.last_four}</strong>
              </li>
            ))}
          </ul>
          {mayNote && <Button onClick={() => setOpen("document")}>{m.people.note}</Button>}
        </section>
        </div>
      </div>
      {open === "edit" && <Rename party={party} close={close} />}
      {open === "merge" && <Merge party={party} close={close} />}
      {open === "contact" && (
        <FormDialog
          title={m.people.addContact}
          submit={m.common.add}
          close={close}
          send={(values) => (api, path) =>
            api.POST(`${S}/parties/{party_id}/contact-points`, {
              params: { path: { ...path, party_id: party.id } },
              body: { kind: required(values, "kind") as Contact["kind"], value: required(values, "value") },
            })
          }
        >
          <Pick name="kind" label={m.flat.kind} options={{ phone: m.people.phone, email: m.people.email }} />
          <Text name="value" label={m.people.contactValue} required autoFocus />
        </FormDialog>
      )}
      {open === "document" && (
        <FormDialog
          title={m.people.note}
          close={close}
          send={(values) => (api, path) =>
            api.POST(`${S}/parties/{party_id}/identity-documents`, {
              params: { path: { ...path, party_id: party.id } },
              body: {
                kind: required(values, "kind") as Schemas["DocumentKind"],
                last_four: required(values, "last_four"),
              },
            })
          }
        >
          <Pick name="kind" label={m.people.document} options={m.documentKind} />
          <Text name="last_four" label={m.people.lastFour} help={m.people.noAadhaar} required maxLength={4} />
        </FormDialog>
      )}
    </>
  );
}

function Flats({ party }: { party: Party }) {
  const societyId = useSocietyId();
  const flats = useFlatsOf([party])?.get(party.id) ?? [];
  if (flats.length === 0) return null;
  return (
    <section className="panel">
      <h2>{m.people.flats}</h2>
      <ul className="rows">
        {flats.map((flat) => (
          <li key={flat.unit_id}>
            <Link to="/s/$societyId/flats/$unitId" params={{ societyId, unitId: flat.unit_id }}>
              {flat.label}
            </Link>
            <strong>
              {flat.owns ? (flat.lives_there ? m.people.ownsAndLives : m.people.owns) : m.people.lives}
            </strong>
          </li>
        ))}
      </ul>
    </section>
  );
}

function ContactRow({ contact, party }: { contact: Contact; party: Party }) {
  const mayLook = useMay("people.contact.read");
  const mayChange = useMay("people.party.update");
  const mayInvite = useMay("access.invitation.create");
  const [value, setValue] = useState(contact.value);
  const [invited, setInvited] = useState(false);
  const at = (path: { society_id: string }) => ({ params: { path: { ...path, contact_id: contact.id } } });
  const reveal = useChange<Schemas["RevealedContact"]>(
    () => (api, path) => api.POST(`${S}/contact-points/{contact_id}/reveal`, at(path)),
    (shown) => setValue(shown.value),
  );
  const invite = useChange(
    () => (api, path) => api.POST(`${S}/contact-points/{contact_id}/invite`, at(path)),
    () => setInvited(true),
  );
  const remove = useChange(() => (api, path) => api.POST(`${S}/contact-points/{contact_id}/remove`, at(path)));
  const error = reveal.error ?? invite.error ?? remove.error;
  return (
    <li>
      <strong>{value ?? contact.hint}</strong>
      <span className="row-actions">
        {!value && mayLook && (
          <Button busy={reveal.isPending} onClick={() => reveal.mutate()}>
            {m.people.show}
          </Button>
        )}
        {mayInvite && !party.signs_in && !invited && (
          <Button busy={invite.isPending} onClick={() => invite.mutate()}>
            {m.people.invite}
          </Button>
        )}
        {mayChange && (
          <Button busy={remove.isPending} onClick={() => remove.mutate()}>
            {m.common.remove}
          </Button>
        )}
      </span>
      <span className="quiet">
        {contact.visibility === "committee" ? m.people.shared : m.people.private}
        {invited && ` ${m.people.invited}`}
      </span>
      {error && <Failure error={error} />}
    </li>
  );
}

function Rename({ party, close }: { party: Party; close: () => void }) {
  return (
    <FormDialog
      title={m.people.rename}
      close={close}
      send={(values) => (api, path) =>
        api.PUT(`${S}/parties/{party_id}`, {
          params: { path: { ...path, party_id: party.id } },
          body: {
            version: party.version,
            kind: required(values, "kind") as Party["kind"],
            display_name: required(values, "display_name"),
          },
        })
      }
    >
      <Text name="display_name" label={m.people.name} required defaultValue={party.display_name} autoFocus />
      <Pick
        name="kind"
        label={m.flat.kind}
        defaultValue={party.kind}
        options={{ person: m.people.person, organisation: m.people.organisation }}
      />
    </FormDialog>
  );
}

function Merge({ party, close }: { party: Party; close: () => void }) {
  const societyId = useSocietyId();
  const navigate = useNavigate();
  const [into, setInto] = useState<Person | null>(null);
  return (
    <ReasonDialog<Party>
      title={m.people.mergeTitle(party.display_name)}
      help={m.people.mergeHelp}
      submit={m.people.merge}
      close={close}
      send={(reason) => (api, path) =>
        api.POST(`${S}/parties/{party_id}/merge`, {
          params: { path: { ...path, party_id: party.id } },
          body: { into: into?.id ?? "", reason },
        })
      }
      done={(kept) => void navigate({ to: "/s/$societyId/people/$partyId", params: { societyId, partyId: kept.id } })}
    >
      <PersonPicker name="into" label={m.people.keep} value={into} choose={setInto} />
    </ReasonDialog>
  );
}

// Acting for somebody else

type Representation = Schemas["RepresentationView"];

function Representations({ party }: { party: Party }) {
  const maySee = useMay("people.representation.read");
  const mayPropose = useMay("people.representation.create");
  const mayDecide = useMay("people.representation.approve");
  const [open, setOpen] = useState(false);
  const [step, setStep] = useState<{ row: Representation; what: "approve" | "reject" | "end" } | null>(null);
  const list = useRead(
    ["representations"],
    (api, path) => api.GET(`${S}/representations`, { params: { path, query: { limit: 100 } } }),
    maySee,
  );
  if (!maySee) return null;
  const rows = (list.data?.items ?? []).filter(
    (row) => [row.representative.id, row.represented.id].includes(party.id) && row.status !== "rejected",
  );
  return (
    <section className="panel">
      <h2>{m.acting.title}</h2>
      <p className="quiet">{m.acting.help}</p>
      <ul className="rows">
        {rows.map((row) => (
          <li key={row.id} className={row.status === "ended" ? "past" : ""}>
            <span>{m.acting.line(row.representative.display_name, row.represented.display_name)}</span>
            <Badge tone={row.status === "active" ? "good" : row.status === "proposed" ? "warn" : "plain"}>
              {m.acting.status[row.status]}
            </Badge>
            <span className="quiet">
              {row.powers.map((power) => m.acting.power[power]).join(", ")}. {m.flat.since(formatDay(row.valid_from))}
            </span>
            <span className="row-actions">
              {row.status === "proposed" && mayDecide && (
                <>
                  <Button onClick={() => setStep({ row, what: "approve" })}>{m.common.agree}</Button>
                  <Button onClick={() => setStep({ row, what: "reject" })}>{m.common.refuse}</Button>
                </>
              )}
              {["proposed", "active"].includes(row.status) && mayPropose && (
                <Button onClick={() => setStep({ row, what: "end" })}>{m.common.end}</Button>
              )}
            </span>
          </li>
        ))}
      </ul>
      {mayPropose && !party.merged_into && <Button onClick={() => setOpen(true)}>{m.acting.add}</Button>}
      {open && <ActFor party={party} close={() => setOpen(false)} />}
      {step && (
        <ReasonDialog
          title={m.acting.line(step.row.representative.display_name, step.row.represented.display_name)}
          submit={m.common[({ approve: "agree", reject: "refuse", end: "end" } as const)[step.what]]}
          close={() => setStep(null)}
          send={(reason) => (api, path) =>
            api.POST(`${S}/representations/{representation_id}/${step.what}`, {
              params: { path: { ...path, representation_id: step.row.id } },
              body: { reason },
            })
          }
        />
      )}
    </section>
  );
}

function ActFor({ party, close }: { party: Party; close: () => void }) {
  const [whom, setWhom] = useState<Person | null>(null);
  return (
    <FormDialog
      title={m.acting.newTitle(party.display_name)}
      submit={m.common.propose}
      close={close}
      send={(values) => (api, path) =>
        api.POST(`${S}/representations`, {
          params: { path },
          body: {
            representative_id: party.id,
            represented_id: whom?.id ?? "",
            basis: required(values, "basis") as Representation["basis"],
            powers: values.getAll("powers") as Representation["powers"],
            document: required(values, "document"),
            valid_from: required(values, "valid_from"),
            valid_until: entry(values, "valid_until"),
          },
        })
      }
    >
      <PersonPicker name="represented_id" label={m.acting.whom} value={whom} choose={setWhom} />
      <Pick name="basis" label={m.acting.basisLabel} options={m.acting.basis} />
      <fieldset>
        <legend>{m.acting.powers}</legend>
        {Object.entries(m.acting.power).map(([value, label]) => (
          <label key={value}>
            <input type="checkbox" name="powers" value={value} />
            {label}
          </label>
        ))}
      </fieldset>
      <Text name="document" label={m.acting.document} required />
      <div className="pair">
        <Text name="valid_from" label={m.flat.from} type="date" required defaultValue={today()} />
        <Text name="valid_until" label={m.common.until} help={m.common.optional} type="date" />
      </div>
    </FormDialog>
  );
}
