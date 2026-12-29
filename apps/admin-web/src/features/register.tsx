import type { Schemas } from "@hsp/api-client";
import { formatDay, today } from "@hsp/domain";
import { Badge, Button, Failure, Loading } from "@hsp/ui-web";
import { Link } from "@tanstack/react-router";
import { type ReactNode, useState } from "react";

import { useMay, useSocietyId } from "../app/api";
import { S, useChange, useRead } from "../app/calls";
import { entry, FormDialog, Pick, required, Text, useFormErrors } from "../app/form";
import { m } from "../i18n";
import { type Person, PersonPicker } from "./person-picker";
import { useProfile } from "./queries";

type Register = Schemas["UnitRegisterView"];
type Ownership = Schemas["OwnershipView"];
type Occupancy = Schemas["OccupancyView"];

/** "since 3 Jan 2020", "3 Jan 2020 to 1 Mar 2024", or that nobody knows. The end is the first day on
 * which it no longer held. */
export function period(row: { since: string | null; until: string | null }): string {
  const since = row.since ? formatDay(row.since) : m.register.longAgo;
  return row.until ? m.register.fromTo(since, formatDay(row.until)) : m.flat.since(since);
}

const over = (row: { until: string | null }) => row.until !== null && row.until <= today();

function PersonLink({ person }: { person: Schemas["PersonView"] }) {
  const societyId = useSocietyId();
  if (!useMay("people.party.read")) return <>{person.display_name}</>;
  return (
    <Link to="/s/$societyId/people/$partyId" params={{ societyId, partyId: person.id }}>
      {person.display_name}
    </Link>
  );
}

function Past({ children }: { children: ReactNode[] }) {
  return children.length === 0 ? null : (
    <details>
      <summary>{m.register.earlier(children.length)}</summary>
      <ul className="rows">{children}</ul>
    </details>
  );
}

export function FlatRegister({ unitId }: { unitId: string }) {
  const query = useRead(["register", "unit", unitId], (api, path) =>
    api.GET(`${S}/units/{unit_id}/register`, { params: { path: { ...path, unit_id: unitId } } }),
  );
  const seesMembers = useMay("property.member.read");
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  return (
    <>
      <Owners register={query.data} />
      <Living register={query.data} />
      <Parking register={query.data} />
      {seesMembers && <Members register={query.data} />}
    </>
  );
}

// Owners

function Owners({ register }: { register: Register }) {
  const mayChange = useMay("property.register.update");
  const [open, setOpen] = useState<"new" | Ownership | null>(null);
  const [now, past] = [register.ownership.filter((row) => !over(row)), register.ownership.filter(over)];
  return (
    <section className="panel">
      <h2>{m.register.owners}</h2>
      {now.length === 0 && <p>{m.register.noOwners}</p>}
      {now.map((row) => (
        <div key={row.id} className="entry">
          <ul className="people">
            {row.owners.map((owner) => (
              <li key={owner.id}>
                <PersonLink person={owner} />
                {owner.numerator && (
                  <span className="quiet">
                    {owner.numerator}/{owner.denominator}
                  </span>
                )}
              </li>
            ))}
          </ul>
          <p className="quiet">
            {[period(row), row.basis !== "unknown" && m.basis[row.basis], row.document].filter(Boolean).join(". ")}
          </p>
          {mayChange && (
            <button type="button" className="as-link" onClick={() => setOpen(row)}>
              {m.register.correct}
            </button>
          )}
        </div>
      ))}
      <Past>
        {past.map((row) => (
          <li key={row.id} className="past">
            <span>{row.owners.map((owner) => owner.display_name).join(", ")}</span>
            <span className="quiet">{period(row)}</span>
          </li>
        ))}
      </Past>
      {mayChange && (
        <Button onClick={() => setOpen("new")}>{now.length ? m.register.transfer : m.register.recordOwners}</Button>
      )}
      {open && (
        <OwnersDialog
          unitId={register.unit_id}
          first={register.ownership.length === 0}
          wrong={open === "new" ? null : open}
          close={() => setOpen(null)}
        />
      )}
    </section>
  );
}

interface OwnerRow {
  key: number;
  person: Person | null;
  share: string;
}

function OwnersDialog(props: { unitId: string; first: boolean; wrong: Ownership | null; close: () => void }) {
  const { wrong } = props;
  const [rows, setRows] = useState<OwnerRow[]>(
    wrong
      ? wrong.owners.map((owner, key) => ({
          key,
          person: owner,
          share: owner.numerator ? `${owner.numerator}/${owner.denominator}` : "",
        }))
      : [{ key: 0, person: null, share: "" }],
  );
  const change = (key: number, part: Partial<OwnerRow>) =>
    setRows(rows.map((row) => (row.key === key ? { ...row, ...part } : row)));
  return (
    <FormDialog
      title={wrong ? m.register.correctTitle : props.first ? m.register.recordOwners : m.register.transfer}
      wide
      close={props.close}
      send={(values) => (api, path) => {
        const owners = rows.flatMap(({ person, share }, place) => {
          const [numerator, denominator] = share.split("/").map(Number);
          // Without anybody the first row is sent as it is, and the server says what is missing.
          return person || place === 0
            ? [{ party_id: person?.id ?? "", ...(numerator && denominator ? { numerator, denominator } : {}) }]
            : [];
        });
        const body = {
          owners,
          primary_party_id: owners[0]?.party_id ?? "",
          since: entry(values, "since"),
          basis: required(values, "basis") as Ownership["basis"],
          document: entry(values, "document"),
        };
        return wrong
          ? api.POST(`${S}/ownership-tenures/{tenure_id}/correct`, {
              params: { path: { ...path, tenure_id: wrong.id } },
              body: { ...body, reason: required(values, "reason") },
            })
          : api.POST(`${S}/units/{unit_id}/ownership`, {
              params: { path: { ...path, unit_id: props.unitId } },
              body,
            });
      }}
    >
      {!wrong && !props.first && <p>{m.register.transferHelp}</p>}
      {rows.map((row, place) => (
        <div key={row.key} className="owner-row">
          <PersonPicker
            name={`owners.${place}.party_id`}
            label={place === 0 ? m.register.firstOwner : m.register.anotherOwner}
            value={row.person}
            choose={(person) => change(row.key, { person })}
          />
          <label>
            {m.register.share}
            <input
              value={row.share}
              placeholder="1/2"
              pattern="[1-9][0-9]*/[1-9][0-9]*"
              onChange={(event) => change(row.key, { share: event.target.value })}
            />
          </label>
          {rows.length > 1 && (
            <Button onClick={() => setRows(rows.filter((other) => other.key !== row.key))}>{m.common.remove}</Button>
          )}
        </div>
      ))}
      <OwnersError />
      <Button onClick={() => setRows([...rows, { key: Date.now(), person: null, share: "" }])}>
        {m.register.addOwner}
      </Button>
      <div className="pair spaced">
        <Text
          name="since"
          label={m.common.since}
          type="date"
          required={!props.first && !wrong}
          defaultValue={wrong?.since ?? (props.first ? "" : today())}
          help={props.first || wrong ? m.register.unknownDate : undefined}
        />
        <Pick name="basis" label={m.register.basis} options={m.basis} defaultValue={wrong?.basis ?? "resale"} />
      </div>
      <Text
        name="document"
        label={m.register.document}
        help={m.common.optional}
        defaultValue={wrong?.document ?? ""}
      />
      {wrong && <Text name="reason" label={m.common.reason} required minLength={3} />}
    </FormDialog>
  );
}

function OwnersError() {
  const code = useFormErrors().owners;
  return code ? <p className="field-error">{m.fields[code] ?? m.fields.other}</p> : null;
}

// Living there

function Living({ register }: { register: Register }) {
  const mayMove = useMay("property.occupancy.manage");
  const [open, setOpen] = useState(false);
  const [now, past] = [register.occupancies.filter((row) => !over(row)), register.occupancies.filter(over)];
  return (
    <section className="panel">
      <h2>{m.register.living}</h2>
      {now.length === 0 && <p>{m.register.empty}</p>}
      {now.map((row) => (
        <Household key={row.id} row={row} />
      ))}
      <Past>
        {past.map((row) => (
          <li key={row.id} className="past">
            <span>
              {row.primary.display_name}, {m.occupancy[row.kind].toLowerCase()}
            </span>
            <span className="quiet">
              {period(row)}
              {row.end_reason && `. ${row.end_reason}`}
            </span>
          </li>
        ))}
      </Past>
      {mayMove && now.length === 0 && <Button onClick={() => setOpen(true)}>{m.register.moveIn}</Button>}
      {open && <MoveIn register={register} close={() => setOpen(false)} />}
    </section>
  );
}

type HouseholdStep = "end" | "lease" | "person" | "children" | "vehicle";

function Household({ row }: { row: Occupancy }) {
  const mayMove = useMay("property.occupancy.manage");
  const mayManage = useMay("property.household.manage");
  const [open, setOpen] = useState<HouseholdStep | null>(null);
  const [who, setWho] = useState<Person | null>(null);
  const close = () => {
    setOpen(null);
    setWho(null);
  };
  const removePerson = useChange<unknown, string>((occupant_id) => (api, path) =>
    api.POST(`${S}/occupants/{occupant_id}/end`, { params: { path: { ...path, occupant_id } } }),
  );
  const removeVehicle = useChange<unknown, string>((vehicle_id) => (api, path) =>
    api.POST(`${S}/vehicles/{vehicle_id}/end`, { params: { path: { ...path, vehicle_id } } }),
  );
  const at = (path: { society_id: string }) => ({ path: { ...path, occupancy_id: row.id } });
  const let_ = row.kind === "let" || row.kind === "company";
  const vehicles = row.vehicles.filter((one) => !over(one));
  const error = removePerson.error ?? removeVehicle.error;
  return (
    <div className="entry">
      <p>
        <Badge tone={let_ ? "blue" : "good"}>{m.occupancy[row.kind]}</Badge>{" "}
        <span className="quiet">
          {period(row)}
          {row.since && row.since > today() && ` (${m.register.notYet})`}
        </span>
      </p>
      {error && <Failure error={error} />}
      <ul className="people">
        {row.occupants
          .filter((one) => !over(one))
          .map((one) => (
            <li key={one.occupant_id}>
              <PersonLink person={one} />
              <span className="quiet">{m.relationship[one.relationship]}</span>
              {mayManage && one.relationship !== "primary" && (
                <button
                  type="button"
                  className="as-link"
                  aria-label={m.register.removeOne(one.display_name)}
                  onClick={() => removePerson.mutate(one.occupant_id)}
                >
                  {m.common.remove}
                </button>
              )}
            </li>
          ))}
        {row.children_count > 0 && <li>{m.register.children(row.children_count)}</li>}
        {vehicles.map((one) => (
          <li key={one.id}>
            <span className="plate">{one.registration_number}</span>
            <span className="quiet">{m.vehicle[one.kind]}</span>
            {mayManage && (
              <button
                type="button"
                className="as-link"
                aria-label={m.register.removeOne(one.registration_number)}
                onClick={() => removeVehicle.mutate(one.id)}
              >
                {m.common.remove}
              </button>
            )}
          </li>
        ))}
      </ul>
      {row.lease && (
        <p className="quiet">
          {m.register.leaseLine(formatDay(row.lease.starts), formatDay(row.lease.ends))}{" "}
          {m.policeCheck[row.lease.police_check]}.
        </p>
      )}
      <div className="actions">
        {mayManage && <Button onClick={() => setOpen("person")}>{m.register.addPerson}</Button>}
        {mayManage && <Button onClick={() => setOpen("vehicle")}>{m.register.addVehicle}</Button>}
        {mayManage && <Button onClick={() => setOpen("children")}>{m.register.setChildren}</Button>}
        {mayMove && let_ && <Button onClick={() => setOpen("lease")}>{m.register.lease}</Button>}
        {mayMove && <Button onClick={() => setOpen("end")}>{m.register.moveOut}</Button>}
      </div>
      {open === "end" && (
        <FormDialog
          title={m.register.moveOutTitle(row.primary.display_name)}
          submit={m.register.moveOut}
          close={close}
          send={(values) => (api, path) =>
            api.POST(`${S}/occupancies/{occupancy_id}/end`, {
              params: at(path),
              body: { on: required(values, "on"), reason: required(values, "reason") },
            })
          }
        >
          <p>{m.register.moveOutHelp}</p>
          <Text name="on" label={m.register.firstDayOut} type="date" required defaultValue={today()} />
          <Text name="reason" label={m.common.reason} required minLength={3} />
        </FormDialog>
      )}
      {open === "lease" && (
        <FormDialog
          title={m.register.lease}
          close={close}
          send={(values) => (api, path) =>
            api.PUT(`${S}/occupancies/{occupancy_id}/lease`, {
              params: at(path),
              body: { version: row.lease?.version ?? null, ...leaseOf(values)! },
            })
          }
        >
          <LeaseFields lease={row.lease} />
        </FormDialog>
      )}
      {open === "person" && (
        <FormDialog
          title={m.register.addPerson}
          submit={m.common.add}
          close={close}
          send={(values) => (api, path) =>
            api.POST(`${S}/occupancies/{occupancy_id}/occupants`, {
              params: at(path),
              body: {
                party_id: who?.id ?? null,
                relationship: required(values, "relationship") as Schemas["Relationship"],
              },
            })
          }
        >
          <PersonPicker name="party_id" label={m.people.person} value={who} choose={setWho} />
          <Pick name="relationship" label={m.register.relationship} options={otherRelationships} />
          <p className="quiet">{m.people.adultsOnly}</p>
        </FormDialog>
      )}
      {open === "vehicle" && (
        <FormDialog
          title={m.register.addVehicle}
          submit={m.common.add}
          close={close}
          send={(values) => (api, path) =>
            api.POST(`${S}/occupancies/{occupancy_id}/vehicles`, {
              params: at(path),
              body: {
                kind: required(values, "kind") as Schemas["VehicleKind"],
                registration_number: required(values, "registration_number"),
              },
            })
          }
        >
          <Text name="registration_number" label={m.register.plate} required placeholder="MH 12 AB 1234" autoFocus />
          <Pick name="kind" label={m.flat.kind} options={m.vehicle} />
        </FormDialog>
      )}
      {open === "children" && (
        <FormDialog
          title={m.register.setChildren}
          close={close}
          send={(values) => (api, path) =>
            api.PUT(`${S}/occupancies/{occupancy_id}/children`, {
              params: at(path),
              body: { children_count: Number(values.get("children_count")) },
            })
          }
        >
          <Children count={row.children_count} />
        </FormDialog>
      )}
    </div>
  );
}

const { primary: _primary, ...otherRelationships } = m.relationship;

export function Children({ count }: { count: number }) {
  return (
    <Text
      name="children_count"
      label={m.register.childrenLabel}
      help={m.register.childrenHelp}
      type="number"
      min={0}
      max={30}
      required
      defaultValue={count}
    />
  );
}

function LeaseFields({ lease, later }: { lease?: Schemas["LeaseView"] | null; later?: boolean }) {
  return (
    <>
      <div className="pair">
        <Text name="starts" label={m.register.leaseFrom} type="date" required defaultValue={lease?.starts ?? today()} />
        <Text
          name="ends"
          label={m.register.leaseTo}
          type="date"
          required={!later}
          help={later ? m.register.leaseLater : undefined}
          defaultValue={lease?.ends ?? ""}
        />
      </div>
      <div className="pair">
        <Text
          name="agreement"
          label={m.register.agreement}
          help={m.common.optional}
          defaultValue={lease?.document ?? ""}
        />
        <Pick
          name="police_check"
          label={m.register.police}
          options={m.policeCheck}
          defaultValue={lease?.police_check ?? "not_started"}
        />
      </div>
    </>
  );
}

const leaseOf = (values: FormData) =>
  values.get("ends")
    ? {
        starts: required(values, "starts"),
        ends: required(values, "ends"),
        document: entry(values, "agreement"),
        police_check: required(values, "police_check") as Schemas["PoliceCheck"],
      }
    : null;

function MoveIn({ register, close }: { register: Register; close: () => void }) {
  const owners = register.ownership.find((row) => !over(row))?.owners ?? [];
  const [kind, setKind] = useState<Occupancy["kind"]>(owners.length ? "owner" : "let");
  const [tenant, setTenant] = useState<Person | null>(null);
  const [ownerId, setOwnerId] = useState(owners[0]?.id ?? "");
  return (
    <FormDialog
      title={m.register.moveInTitle(register.unit_label)}
      submit={m.register.moveIn}
      wide
      close={close}
      send={(values) => (api, path) =>
        api.POST(`${S}/units/{unit_id}/occupancies`, {
          params: { path: { ...path, unit_id: register.unit_id } },
          body: {
            kind,
            primary_party_id: kind === "owner" ? ownerId : (tenant?.id ?? ""),
            since: entry(values, "since"),
            household: 1,
            children_count: Number(values.get("children_count")),
            others: [],
            lease: leaseOf(values),
          },
        })
      }
    >
      <fieldset>
        <legend>{m.register.whoLives}</legend>
        {(Object.keys(m.occupancy) as Occupancy["kind"][])
          .filter((value) => value !== "owner" || owners.length > 0)
          .map((value) => (
            <label key={value}>
              <input type="radio" name="kind" checked={kind === value} onChange={() => setKind(value)} />
              {m.occupancy[value]}
            </label>
          ))}
      </fieldset>
      {kind === "owner" ? (
        <Pick
          name="primary_party_id"
          label={m.register.headOwner}
          options={Object.fromEntries(owners.map((owner) => [owner.id, owner.display_name]))}
          value={ownerId}
          onChange={(event) => setOwnerId(event.target.value)}
        />
      ) : (
        <PersonPicker name="primary_party_id" label={m.register.head} value={tenant} choose={setTenant} />
      )}
      <div className="pair">
        <Text name="since" label={m.common.since} type="date" defaultValue={today()} help={m.register.unknownDate} />
        <Children count={0} />
      </div>
      {(kind === "let" || kind === "company") && <LeaseFields later />}
      <p className="quiet">{m.register.othersLater}</p>
    </FormDialog>
  );
}

function Parking({ register }: { register: Register }) {
  const societyId = useSocietyId();
  const rows = register.parking.filter((row) => !over(row));
  return (
    <section className="panel">
      <h2>{m.parking.ofFlat}</h2>
      {rows.length === 0 && <p>{m.parking.none}</p>}
      <ul className="people">
        {rows.map((row) => (
          <li key={row.slot_id}>
            <span className="plate">{row.label}</span>
            <span className="quiet">{period(row)}</span>
          </li>
        ))}
      </ul>
      <Link to="/s/$societyId/parking" params={{ societyId }}>
        {m.parking.title}
      </Link>
    </section>
  );
}

// Members and share certificates

function Members({ register }: { register: Register }) {
  const mayManage = useMay("property.member.manage");
  const law = useProfile().data?.jurisdiction;
  const [open, setOpen] = useState<
    "member" | "certificate" | { member: string } | { certificate: string } | null
  >(null);
  const [who, setWho] = useState<Person | null>(null);
  const [holders, setHolders] = useState<Person[]>([]);
  const present = register.members.filter((row) => !over(row));
  const close = () => {
    setOpen(null);
    setWho(null);
    setHolders([]);
  };
  const unit = (path: { society_id: string }) => ({ path: { ...path, unit_id: register.unit_id } });
  return (
    <section className="panel">
      <h2>{m.members.title}</h2>
      {present.length === 0 && <p>{m.members.none}</p>}
      <ul className="rows">
        {present.map((row) => (
          <li key={row.id}>
            <span>
              {row.holder_order}. <PersonLink person={row.party} />
            </span>
            <strong>{m.memberClass[row.member_class]}</strong>
            <span className="quiet">
              {m.members.number(row.register_number)}. {period(row)}{" "}
              {mayManage && (
                <button type="button" className="as-link" onClick={() => setOpen({ member: row.id })}>
                  {m.common.end}
                </button>
              )}
            </span>
          </li>
        ))}
        {register.certificates.map((row) => (
          <li key={row.id} className={over(row) ? "past" : ""}>
            <span>{m.members.certificate(row.number)}</span>
            <strong>{m.members.shares(row.shares)}</strong>
            <span className="quiet">
              {row.holders.map((holder) => holder.display_name).join(", ")}
              {row.first_share && `, ${m.members.numbers(row.first_share, row.last_share!)}`}
              {row.ended_as ? `. ${m.members.ended[row.ended_as]}` : ". "}
              {!row.ended_as && mayManage && (
                <button type="button" className="as-link" onClick={() => setOpen({ certificate: row.id })}>
                  {m.common.end}
                </button>
              )}
            </span>
          </li>
        ))}
      </ul>
      {mayManage && (
        <div className="actions">
          <Button onClick={() => setOpen("member")}>{m.members.add}</Button>
          {law?.issues_share_certificates && present.length > 0 && (
            <Button
              onClick={() => {
                setHolders(present.map((row) => row.party));
                setOpen("certificate");
              }}
            >
              {m.members.addCertificate}
            </Button>
          )}
        </div>
      )}
      {open === "member" && (
        <FormDialog
          title={m.members.add}
          close={close}
          send={(values) => (api, path) =>
            api.POST(`${S}/units/{unit_id}/members`, {
              params: unit(path),
              body: {
                party_id: who?.id ?? "",
                member_class: required(values, "member_class") as Schemas["MemberClass"],
                register_number: required(values, "register_number"),
                holder_order: Number(values.get("holder_order")),
                since: entry(values, "since"),
              },
            })
          }
        >
          <PersonPicker name="party_id" label={m.people.person} value={who} choose={setWho} />
          <div className="pair">
            <Pick
              name="member_class"
              label={m.members.class}
              options={Object.fromEntries((law?.member_classes ?? []).map((one) => [one, m.memberClass[one]]))}
            />
            <Text
              name="holder_order"
              label={m.members.order}
              type="number"
              min={1}
              max={20}
              required
              defaultValue={present.length + 1}
            />
          </div>
          <div className="pair">
            <Text name="register_number" label={m.members.registerNumber} required maxLength={40} />
            <Text name="since" label={m.common.since} type="date" help={m.register.unknownDate} />
          </div>
        </FormDialog>
      )}
      {open === "certificate" && (
        <FormDialog
          title={m.members.addCertificate}
          close={close}
          send={(values) => (api, path) =>
            api.POST(`${S}/units/{unit_id}/share-certificates`, {
              params: unit(path),
              body: {
                number: required(values, "number"),
                shares: Number(values.get("shares")),
                first_share: Number(values.get("first_share")) || null,
                last_share: Number(values.get("last_share")) || null,
                holders: holders.map((holder) => holder.id),
                since: entry(values, "since"),
              },
            })
          }
        >
          <p>{m.members.holders(holders.map((holder) => holder.display_name).join(", "))}</p>
          <div className="pair">
            <Text name="number" label={m.members.certificateNumber} required maxLength={40} autoFocus />
            <Text name="shares" label={m.members.count} type="number" min={1} required />
          </div>
          <div className="pair">
            <Text name="first_share" label={m.members.first} type="number" min={1} help={m.common.optional} />
            <Text name="last_share" label={m.members.last} type="number" min={1} help={m.common.optional} />
          </div>
          <Text name="since" label={m.members.issued} type="date" help={m.register.unknownDate} />
        </FormDialog>
      )}
      {open !== null && typeof open === "object" && (
        <FormDialog
          title={"member" in open ? m.members.endMember : m.members.endCertificate}
          submit={m.common.end}
          close={close}
          send={(values) => (api, path) => {
            const body = { on: required(values, "on"), reason: required(values, "reason") };
            return "member" in open
              ? api.POST(`${S}/member-records/{record_id}/end`, {
                  params: { path: { ...path, record_id: open.member } },
                  body,
                })
              : api.POST(`${S}/share-certificates/{certificate_id}/end`, {
                  params: { path: { ...path, certificate_id: open.certificate } },
                  body: { ...body, ended_as: required(values, "ended_as") as Schemas["CertificateEnd"] },
                });
          }}
        >
          {"certificate" in open && <Pick name="ended_as" label={m.members.how} options={m.members.ended} />}
          <Text name="on" label={m.common.on} type="date" required defaultValue={today()} />
          <Text name="reason" label={m.common.reason} required minLength={3} />
        </FormDialog>
      )}
    </section>
  );
}
