import type { Schemas } from "@hsp/api-client";
import { fieldErrors, formatDay, formatInstant, today } from "@hsp/domain";
import { S, useChange, useRead, useSocietyId } from "@hsp/society-client";
import { useRouter } from "expo-router";
import { useState } from "react";
import { View } from "react-native";

import {
  Badge,
  Button,
  Card,
  Choice,
  DayField,
  Failure,
  Field,
  Heading,
  Line,
  LinkButton,
  Loading,
  Quiet,
  Screen,
  Sheet,
  Title,
  Words,
} from "../components/ui";
import { m } from "../i18n";
import { OTHERS, type Other, useHomes } from "./homes";

type Application = Schemas["ApplicationView"];
type Status = Application["status"];

const TONE: Record<Status, "plain" | "blue" | "good" | "warn" | "bad"> = {
  draft: "plain",
  submitted: "warn",
  under_verification: "blue",
  info_requested: "warn",
  approved: "good",
  rejected: "bad",
  moved_in: "good",
  lapsed: "plain",
  withdrawn: "plain",
};
const StatusBadge = ({ status }: { status: Status }) => (
  <Badge tone={TONE[status]}>{m.applicationStatus[status]}</Badge>
);
const OVER: Status[] = ["moved_in", "lapsed", "withdrawn"];

/** The applications of one flat that still go on, and those that were refused. */
export function OpenApplications({ unitId }: { unitId: string }) {
  const router = useRouter();
  const societyId = useSocietyId();
  const list = useRead(["my-applications"], (api, path) =>
    api.GET(`${S}/my-tenant-applications`, { params: { path } }),
  );
  const rows = list.data?.items.filter((row) => row.unit_id === unitId && !OVER.includes(row.status)) ?? [];
  if (rows.length === 0) return null;
  return (
    <Card>
      <Heading>{m.letting.open}</Heading>
      {rows.map((row, place) => (
        <View key={row.id}>
          <Line
            first={place === 0}
            title={row.tenant}
            below={m.home.since(formatDay(row.starts_on))}
            end={<StatusBadge status={row.status} />}
          />
          <Button
            title={m.letting.look(row.tenant)}
            onPress={() =>
              router.navigate({
                pathname: "/s/[societyId]/applications/[applicationId]",
                params: { societyId, applicationId: row.id },
              })
            }
          />
        </View>
      ))}
    </Card>
  );
}

interface Adult {
  name: string;
  relationship: Other;
  phone: string;
  email: string;
}
const nobody = (relationship: Adult["relationship"]): Adult => ({ name: "", relationship, phone: "", email: "" });

/** A new application, or the correction of one. */
export function LettingForm(props: { unitId: string; change?: Application; done: (saved: Application) => void }) {
  const { change } = props;
  const [from, setFrom] = useState(change?.starts_on ?? today());
  const [to, setTo] = useState(change?.ends_on ?? "");
  const [children, setChildren] = useState(String(change?.children_count ?? 0));
  const [people, setPeople] = useState<Adult[]>(
    change?.people.map((one) => ({
      name: one.name,
      relationship: one.relationship === "primary" ? "other" : one.relationship,
      phone: "",
      email: "",
    })) ?? [nobody("other")],
  );
  const set = (place: number, part: Partial<Adult>) =>
    setPeople(people.map((one, i) => (i === place ? { ...one, ...part } : one)));
  const send = useChange<Application>(
    () => (api, path) => {
      const body = {
        kind: change?.kind ?? ("let" as const),
        starts_on: from,
        ends_on: to,
        agreement: change?.agreement ?? null,
        children_count: Number(children) || 0,
        people: people.map((one) => ({
          name: one.name.trim(),
          relationship: one.relationship,
          phone: one.phone.trim() || null,
          email: one.email.trim() || null,
        })),
      };
      return change
        ? api.PUT(`${S}/tenant-applications/{application_id}`, {
            params: { path: { ...path, application_id: change.id } },
            body: { ...body, version: change.version },
          })
        : api.POST(`${S}/units/{unit_id}/tenant-applications`, {
            params: { path: { ...path, unit_id: props.unitId } },
            body: { ...body, hand_in: true },
          });
    },
    props.done,
  );
  const errors = fieldErrors(send.error);
  return (
    <>
      <Failure error={send.error} />
      <Card>
        <Heading>{m.letting.agreement}</Heading>
        <DayField label={m.letting.from} value={from} change={setFrom} error={errors.starts_on} />
        <DayField label={m.letting.to} value={to} change={setTo} error={errors.ends_on} />
      </Card>
      {people.map((one, place) => (
        <Card key={place}>
          <Heading>{place === 0 ? m.letting.tenant : m.letting.adult(place + 1)}</Heading>
          <Field
            label={m.home.name}
            value={one.name}
            onChangeText={(name) => set(place, { name })}
            maxLength={120}
            error={errors[`people.${place}.name`]}
          />
          {place > 0 && (
            <Choice
              label={m.letting.relationship}
              options={OTHERS}
              value={one.relationship}
              change={(relationship) => set(place, { relationship })}
            />
          )}
          <Field
            label={m.home.phone}
            help={change ? m.letting.keep : place === 0 ? m.letting.contact : undefined}
            value={one.phone}
            onChangeText={(phone) => set(place, { phone })}
            keyboardType="phone-pad"
            error={errors[`people.${place}.phone`]}
          />
          <Field
            label={m.letting.email}
            value={one.email}
            onChangeText={(email) => set(place, { email })}
            keyboardType="email-address"
            autoCapitalize="none"
            error={errors[`people.${place}.email`]}
          />
          {place > 0 && (
            <LinkButton title={m.common.remove} onPress={() => setPeople(people.filter((_, i) => i !== place))} />
          )}
        </Card>
      ))}
      <Button title={m.letting.addAdult} onPress={() => setPeople([...people, nobody("spouse")])} />
      <Card>
        <Field
          label={m.letting.children}
          help={m.home.childrenHelp}
          value={children}
          onChangeText={setChildren}
          inputMode="numeric"
          maxLength={2}
          error={errors.children_count}
        />
      </Card>
      <Button
        title={change ? m.common.save : m.letting.send}
        look="main"
        busy={send.isPending}
        onPress={() => send.mutate()}
      />
    </>
  );
}

export function NewTenant({ unitId }: { unitId: string }) {
  const router = useRouter();
  const societyId = useSocietyId();
  return (
    <Screen>
      <Back />
      <Title>{m.letting.title}</Title>
      <Words>{m.letting.intro}</Words>
      <LettingForm
        unitId={unitId}
        done={(saved) =>
          router.replace({
            pathname: "/s/[societyId]/applications/[applicationId]",
            params: { societyId, applicationId: saved.id },
          })
        }
      />
    </Screen>
  );
}

function Back() {
  const router = useRouter();
  const societyId = useSocietyId();
  return (
    <View style={{ alignSelf: "flex-start" }}>
      <LinkButton
        title={`‹ ${m.common.back}`}
        label={m.common.back}
        onPress={() =>
          router.canGoBack()
            ? router.back()
            : router.replace({ pathname: "/s/[societyId]/home", params: { societyId } })
        }
      />
    </View>
  );
}

export function OneApplication({ applicationId }: { applicationId: string }) {
  const [step, setStep] = useState<"correct" | "withdraw" | null>(null);
  const [reason, setReason] = useState("");
  const homes = useHomes();
  const query = useRead(["applications", applicationId], (api, path) =>
    api.GET(`${S}/tenant-applications/{application_id}`, {
      params: { path: { ...path, application_id: applicationId } },
    }),
  );
  const at = (path: { society_id: string }) => ({ path: { ...path, application_id: applicationId } });
  const confirm = useChange<unknown>(() => (api, path) =>
    api.POST(`${S}/tenant-applications/{application_id}/confirm`, { params: at(path), body: {} }),
  );
  const handIn = useChange<unknown>(() => (api, path) =>
    api.POST(`${S}/tenant-applications/{application_id}/hand-in`, { params: at(path) }),
  );
  const withdraw = useChange<unknown>(
    () => (api, path) =>
      api.POST(`${S}/tenant-applications/{application_id}/withdraw`, { params: at(path), body: { reason } }),
    () => setStep(null),
  );
  if (query.isPending) return <Loading />;
  const row = query.data;
  if (!row)
    return (
      <Screen>
        <Back />
        <Failure error={query.error} retry={() => void query.refetch()} />
      </Screen>
    );
  const rights = homes.data?.items.find((home) => home.unit_id === row.unit_id && home.ownership)?.may_as_owner ?? [];
  const is = (...states: Status[]) => states.includes(row.status);
  const mayChange = rights.includes("residency.application.create");
  const asked = row.steps.at(-1)?.reason;
  if (step === "correct")
    return (
      <Screen>
        <Title>{m.letting.correct}</Title>
        <LettingForm unitId={row.unit_id} change={row} done={() => setStep(null)} />
        <Button title={m.common.cancel} onPress={() => setStep(null)} />
      </Screen>
    );
  return (
    <Screen>
      <Back />
      <Title>{row.tenant}</Title>
      <Quiet>{row.unit_label}</Quiet>
      <Card>
        <StatusBadge status={row.status} />
        <Words>{m.letting.next[row.status]}</Words>
        {is("info_requested", "rejected") && asked && <Words>{`“${asked}”`}</Words>}
        <Failure error={confirm.error ?? handIn.error} />
        {is("submitted") && rights.includes("residency.application.confirm") && (
          <Button title={m.letting.confirm} look="main" busy={confirm.isPending} onPress={() => confirm.mutate()} />
        )}
        {is("draft", "info_requested") && mayChange && (
          <>
            <Button title={m.letting.correct} onPress={() => setStep("correct")} />
            <Button title={m.letting.handIn} look="main" busy={handIn.isPending} onPress={() => handIn.mutate()} />
          </>
        )}
        {is("draft", "submitted", "under_verification", "info_requested") && mayChange && (
          <Button title={m.letting.withdraw} look="danger" onPress={() => setStep("withdraw")} />
        )}
      </Card>
      <Card>
        <Heading>{m.letting.people}</Heading>
        {row.people.map((one, place) => (
          <Line
            key={one.name}
            first={place === 0}
            title={one.name}
            below={place === 0 ? m.letting.tenant : m.relationship[one.relationship]}
          />
        ))}
        {row.children_count > 0 && <Line title={m.home.children(row.children_count)} />}
        <Quiet>{`${formatDay(row.starts_on)} – ${formatDay(row.ends_on)}`}</Quiet>
      </Card>
      <Card>
        <Heading>{m.letting.history}</Heading>
        {row.steps.map((one, place) => (
          <Line
            key={one.at}
            first={place === 0}
            title={m.applicationStatus[one.status]}
            below={formatInstant(one.at)}
          />
        ))}
      </Card>
      {step === "withdraw" && (
        <Sheet title={m.letting.withdraw} close={() => setStep(null)}>
          <Words>{m.letting.withdrawHelp}</Words>
          <Failure error={withdraw.error} />
          <Field
            label={m.common.reason}
            value={reason}
            onChangeText={setReason}
            error={fieldErrors(withdraw.error).reason}
          />
          <Button
            title={m.letting.withdraw}
            look="danger"
            busy={withdraw.isPending}
            onPress={() => withdraw.mutate()}
          />
        </Sheet>
      )}
    </Screen>
  );
}
