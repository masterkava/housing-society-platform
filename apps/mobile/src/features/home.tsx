import type { Schemas } from "@hsp/api-client";
import { fieldErrors, formatDay } from "@hsp/domain";
import { S, useChange, useMay, useSocietyId } from "@hsp/society-client";
import { useRouter } from "expo-router";
import { type ReactNode, useEffect, useState } from "react";
import { StyleSheet, View } from "react-native";

import { House } from "../components/house";
import {
  Badge,
  Button,
  Card,
  Choice,
  Failure,
  Field,
  FONT,
  Heading,
  Line,
  LinkButton,
  Loading,
  Plate,
  Quiet,
  Screen,
  Sheet,
  Text,
  Words,
} from "../components/ui";
import { m } from "../i18n";
import { BillNews } from "./bill-news";
import { ContractNews } from "./contract-news";
import { ComplaintsCard } from "./complaints/list";
import { HelperQuestions } from "./helpers";
import { type Home, type Other, others, useHomes } from "./homes";
import { OpenApplications } from "./letting";
import { Emergencies, NewNotices } from "./notices";
import { PrivacyNews } from "./privacy";
import { Top } from "./societies";
import { AtTheGate } from "./visitors";

type Household = Schemas["OccupancyView"];

/** Permissions come from the server with each home. Nothing here knows a role. */
const may = {
  household: "property.household.manage",
  vehicles: "property.vehicle.manage",
  trust: "property.delegation.manage",
  letIt: "residency.application.create",
} as const;

export function Homes() {
  const societyId = useSocietyId();
  const homes = useHomes();
  const router = useRouter();
  const guard = useMay("visitors.entry.record");
  const worker = useMay("complaints.complaint.work") && homes.data?.items.length === 0;
  const gate = { pathname: "/s/[societyId]/gate/now", params: { societyId } } as const;
  const onlyGuard = guard && homes.data?.items.length === 0;
  useEffect(() => {
    // Somebody who works here and has no flat has nothing to do on this screen.
    if (onlyGuard) router.replace({ pathname: "/s/[societyId]/gate/now", params: { societyId } });
  }, [onlyGuard, router, societyId]);
  // Where they live comes first.
  const sorted = [...(homes.data?.items ?? [])].sort((a, b) => Number(!a.household) - Number(!b.household));
  return (
    <Screen>
      <Top />
      <Emergencies />
      <AtTheGate />
      <HelperQuestions />
      <NewNotices />
      <BillNews />
      <ContractNews />
      <PrivacyNews />
      {guard && homes.data && homes.data.items.length > 0 && (
        <Button title={m.gate.open} onPress={() => router.navigate(gate)} />
      )}
      {homes.isPending && <Loading />}
      <Failure error={homes.error} retry={() => void homes.refetch()} />
      {homes.data?.items.length === 0 && !worker && (
        <Card>
          <Heading>{m.home.none}</Heading>
          <Words>{m.home.noneHelp}</Words>
        </Card>
      )}
      {sorted.map((home) => (
        <OneHome key={`${home.unit_id}${home.acting_for?.id ?? ""}`} home={home} />
      ))}
      <ComplaintsCard worker={worker} />
    </Screen>
  );
}

function OneHome({ home }: { home: Home }) {
  const { household, ownership, let_to } = home;
  const relation = ownership ? (household ? m.home.both : m.home.owns) : m.home.lives;
  return (
    <View style={s.home}>
      <House floor={home.floor_label}>
        <Text role="heading" aria-level={1} style={s.flat}>
          {home.unit_label}
        </Text>
        <Text style={s.where}>{m.home.where(home.building, home.floor_label)}</Text>
        <Text style={s.where}>{home.acting_for ? m.home.actingFor(home.acting_for.display_name) : relation}</Text>
      </House>
      {household && <People home={home} household={household} />}
      {household && <Vehicles home={home} household={household} />}
      {ownership && !household && <Letting home={home} let_to={let_to} />}
      {ownership && <OpenApplications unitId={home.unit_id} />}
      {ownership && (
        <Card>
          <Heading>{m.home.owners}</Heading>
          {ownership.owners.map((owner, place) => (
            <Line
              key={owner.id}
              first={place === 0}
              title={owner.display_name}
              end={owner.numerator ? <Quiet>{`${owner.numerator}/${owner.denominator}`}</Quiet> : null}
            />
          ))}
          {ownership.since && <Quiet>{m.home.since(formatDay(ownership.since))}</Quiet>}
        </Card>
      )}
      {household && home.may_at_home.includes(may.trust) && <Trust household={household} />}
    </View>
  );
}

function People({ home, household }: { home: Home; household: Household }) {
  const manages = home.may_at_home.includes(may.household);
  const [adding, setAdding] = useState(false);
  const [leaving, setLeaving] = useState<Schemas["OccupantView"] | null>(null);
  const children = useChange<unknown, number>((children_count) => (api, path) =>
    api.PUT(`${S}/occupancies/{occupancy_id}/children`, {
      params: { path: { ...path, occupancy_id: household.id } },
      body: { children_count },
    }),
  );
  const remove = useChange<unknown, string>(
    (occupant_id) => (api, path) =>
      api.POST(`${S}/occupants/{occupant_id}/end`, { params: { path: { ...path, occupant_id } } }),
    () => setLeaving(null),
  );
  const count = household.children_count;
  return (
    <Card>
      <Heading>{m.home.people}</Heading>
      {household.occupants.map((one, place) => (
        <Line
          key={one.occupant_id}
          first={place === 0}
          title={one.display_name}
          below={one.is_me ? m.home.you : m.relationship[one.relationship]}
          end={
            manages &&
            one.relationship !== "primary" &&
            !one.is_me && (
              <LinkButton
                title={m.common.remove}
                label={`${m.common.remove} ${one.display_name}`}
                onPress={() => setLeaving(one)}
              />
            )
          }
        />
      ))}
      <Line
        title={count ? m.home.children(count) : m.home.noChildren}
        below={manages ? m.home.childrenHelp : undefined}
        end={
          manages && (
            <View style={s.stepper}>
              {count > 0 && (
                <LinkButton title="−1" label={m.home.fewer} onPress={() => children.mutate(count - 1)} />
              )}
              <LinkButton title="+1" label={m.home.more} onPress={() => children.mutate(count + 1)} />
            </View>
          )
        }
      />
      <Failure error={children.error} />
      {household.lease && <Quiet>{m.home.leaseUntil(formatDay(household.lease.ends))}</Quiet>}
      {manages && <Button title={m.home.addPerson} onPress={() => setAdding(true)} />}
      {adding && <AddPerson household={household} close={() => setAdding(false)} />}
      {leaving && (
        <Sheet title={m.home.removeAsk(leaving.display_name)} close={() => setLeaving(null)}>
          <Words>{m.home.removeHelp}</Words>
          <Failure error={remove.error} />
          <Button
            title={m.common.remove}
            look="danger"
            busy={remove.isPending}
            onPress={() => remove.mutate(leaving.occupant_id)}
          />
        </Sheet>
      )}
    </Card>
  );
}

function AddPerson({ household, close }: { household: Household; close: () => void }) {
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [relationship, setRelationship] = useState<Other>("spouse");
  const add = useChange<unknown>(
    () => (api, path) =>
      api.POST(`${S}/occupancies/{occupancy_id}/occupants`, {
        params: { path: { ...path, occupancy_id: household.id } },
        body: { display_name: name.trim(), phone: phone.trim() || null, relationship },
      }),
    close,
  );
  const errors = fieldErrors(add.error);
  return (
    <Sheet title={m.home.addPerson} close={close}>
      <Failure error={add.error} />
      <Field
        label={m.home.name}
        value={name}
        onChangeText={setName}
        autoComplete="name"
        maxLength={120}
        error={errors.display_name}
      />
      <Field
        label={m.home.phone}
        help={m.home.phoneHelp}
        value={phone}
        onChangeText={setPhone}
        keyboardType="phone-pad"
        error={errors.phone}
      />
      <Choice label={m.home.relationship} options={others()} value={relationship} change={setRelationship} />
      <Button title={m.common.add} look="main" busy={add.isPending} onPress={() => add.mutate()} />
    </Sheet>
  );
}

function Vehicles({ home, household }: { home: Home; household: Household }) {
  const manages = home.may_at_home.includes(may.vehicles);
  const [adding, setAdding] = useState(false);
  const [plate, setPlate] = useState("");
  const [kind, setKind] = useState<Schemas["VehicleKind"]>("car");
  const add = useChange<unknown>(
    () => (api, path) =>
      api.POST(`${S}/occupancies/{occupancy_id}/vehicles`, {
        params: { path: { ...path, occupancy_id: household.id } },
        body: { kind, registration_number: plate },
      }),
    () => {
      setAdding(false);
      setPlate("");
    },
  );
  const remove = useChange<unknown, string>((vehicle_id) => (api, path) =>
    api.POST(`${S}/vehicles/{vehicle_id}/end`, { params: { path: { ...path, vehicle_id } } }),
  );
  return (
    <Card>
      <Heading>{m.home.vehicles}</Heading>
      {household.vehicles.length === 0 && <Quiet>{m.home.noVehicles}</Quiet>}
      <Failure error={remove.error} />
      {household.vehicles.map((one, place) => (
        <Line
          key={one.id}
          first={place === 0}
          title={<Plate>{one.registration_number}</Plate>}
          below={m.vehicle[one.kind]}
          end={
            manages && (
              <LinkButton
                title={m.common.remove}
                label={`${m.common.remove} ${one.registration_number}`}
                onPress={() => remove.mutate(one.id)}
              />
            )
          }
        />
      ))}
      {home.parking.length > 0 && (
        <Line
          title={m.home.parking}
          end={
            <View style={s.plates}>
              {home.parking.map((label) => (
                <Plate key={label}>{label}</Plate>
              ))}
            </View>
          }
        />
      )}
      {manages && <Button title={m.home.addVehicle} onPress={() => setAdding(true)} />}
      {adding && (
        <Sheet title={m.home.addVehicle} close={() => setAdding(false)}>
          <Failure error={add.error} />
          <Field
            label={m.home.plate}
            value={plate}
            onChangeText={setPlate}
            placeholder="MH 12 AB 1234"
            autoCapitalize="characters"
            autoCorrect={false}
            maxLength={20}
            error={fieldErrors(add.error).registration_number}
          />
          <Choice label={m.home.kind} options={m.vehicle} value={kind} change={setKind} />
          <Button title={m.common.add} look="main" busy={add.isPending} onPress={() => add.mutate()} />
        </Sheet>
      )}
    </Card>
  );
}

function Letting({ home, let_to }: { home: Home; let_to: Home["let_to"] }) {
  const router = useRouter();
  const societyId = useSocietyId();
  const lines: ReactNode = let_to ? (
    <Line
      first
      title={let_to.resident.display_name}
      below={[
        let_to.since && m.home.since(formatDay(let_to.since)),
        let_to.lease && m.home.leaseUntil(formatDay(let_to.lease.ends)),
      ]
        .filter(Boolean)
        .join(". ")}
      end={<Badge tone="blue">{m.occupancy[let_to.kind]}</Badge>}
    />
  ) : (
    <Words>{m.home.empty}</Words>
  );
  return (
    <Card>
      <Heading>{let_to ? m.home.let : m.home.people}</Heading>
      {lines}
      {!let_to && home.may_as_owner.includes(may.letIt) && (
        <Button
          title={m.home.letIt}
          look="main"
          onPress={() =>
            router.navigate({
              pathname: "/s/[societyId]/homes/[unitId]/let",
              params: { societyId, unitId: home.unit_id },
            })
          }
        />
      )}
    </Card>
  );
}

/** Someone in the household looks after a part of it. The main person stays responsible. */
function Trust({ household }: { household: Household }) {
  const [giving, setGiving] = useState(false);
  const others = household.occupants.filter((one) => one.relationship !== "primary" && !one.is_me);
  const [chosen, setChosen] = useState<string | null>(null);
  // The household can change while this is on screen.
  const who = others.some((one) => one.id === chosen) ? chosen! : (others[0]?.id ?? "");
  const [power, setPower] = useState<Schemas["UnitPower"]>("manage_household");
  const give = useChange<unknown>(
    () => (api, path) =>
      api.POST(`${S}/occupancies/{occupancy_id}/delegations`, {
        params: { path: { ...path, occupancy_id: household.id } },
        body: { party_id: who, power },
      }),
    () => setGiving(false),
  );
  const end = useChange<unknown, string>((delegation_id) => (api, path) =>
    api.POST(`${S}/delegations/{delegation_id}/end`, { params: { path: { ...path, delegation_id } } }),
  );
  const nameOf = (id: string) => household.occupants.find((one) => one.id === id)?.display_name ?? "";
  if (others.length === 0 && household.delegations.length === 0) return null;
  return (
    <Card>
      <Heading>{m.home.trust}</Heading>
      <View style={{ paddingBottom: 10 }}>
        <Quiet>{m.home.trustHelp}</Quiet>
      </View>
      <Failure error={end.error} />
      {household.delegations.map((one) => (
        <Line
          key={one.id}
          title={nameOf(one.party_id)}
          below={m.power[one.power]}
          end={
            <LinkButton
              title={m.common.remove}
              label={`${m.common.remove} ${nameOf(one.party_id)}, ${m.power[one.power]}`}
              onPress={() => end.mutate(one.id)}
            />
          }
        />
      ))}
      {others.length > 0 && <Button title={m.home.trustAdd} onPress={() => setGiving(true)} />}
      {giving && (
        <Sheet title={m.home.trustAdd} close={() => setGiving(false)}>
          <Failure error={give.error} />
          <Choice
            label={m.home.trustWho}
            options={Object.fromEntries(others.map((one) => [one.id, one.display_name]))}
            value={who}
            change={setChosen}
          />
          <Choice label={m.home.trustWhat} options={m.power} value={power} change={setPower} />
          <Button title={m.common.save} look="main" busy={give.isPending} onPress={() => give.mutate()} />
        </Sheet>
      )}
    </Card>
  );
}

const s = StyleSheet.create({
  home: { gap: 14, marginBottom: 14 },
  flat: { fontFamily: FONT.heavy, fontSize: 44, lineHeight: 48, letterSpacing: -1, color: "#3d1208" },
  where: { fontFamily: FONT.strong, fontSize: 15, lineHeight: 21, color: "#3d1208" },
  stepper: { flexDirection: "row" },
  plates: { flexDirection: "row", flexWrap: "wrap", gap: 6 },
});
