import type { Schemas } from "@hsp/api-client";
import { fieldErrors, formatNear, formatTime, nearDay, today } from "@hsp/domain";
import { S, useChange, useMySocieties, usePages, useRead, useSocietyId } from "@hsp/society-client";
import { useState } from "react";
import { Share, View } from "react-native";

import {
  Badge,
  Button,
  Card,
  Choice,
  Count,
  DayField,
  Failure,
  Field,
  Figure,
  Heading,
  Line,
  LinkButton,
  Loading,
  Plate,
  Quiet,
  Screen,
  Sheet,
  Title,
  Words,
} from "../components/ui";
import { m } from "../i18n";
import { DailyHelp, HelperQuestions } from "./helpers";
import { Top } from "./societies";

type Visit = Schemas["VisitView"];
type Pass = Schemas["VisitorPassView"];
type Home = Schemas["VisitorHomeView"];
type Visitor = Pick<Visit, "kind" | "visitor_name" | "company">;

/** A phone rings only once push messages are set up, so the app asks while it is open. */
const OFTEN = 8_000;

const useMyVisitors = () =>
  useRead(["my-visitors"], (api, path) => api.GET(`${S}/my-visitors`, { params: { path } }), true, OFTEN);

/** How a visitor is called, whatever is known of them. */
export function visitorName({ kind, visitor_name, company }: Visitor): string {
  if (visitor_name && company) return m.visitors.from(visitor_name, company);
  return visitor_name ?? company ?? m.visitors.somebody[kind];
}

const asks = (visit: Visit) => visit.status === "waiting" || visit.status === "unanswered";

export const VISIT_TONES = {
  waiting: "warn", unanswered: "warn", approved: "good", keep_parcel: "blue", refused: "bad", at_gate: "blue",
  inside: "good", left: "plain", collected: "plain", gone: "plain",
} as const; // prettier-ignore

export function Visitors() {
  const query = useMyVisitors();
  const mine = query.data;
  const others = mine?.open.filter((visit) => !asks(visit)) ?? [];
  return (
    <Screen>
      <Top />
      <Title>{m.tabs.visitors}</Title>
      {query.isPending && <Loading />}
      <Failure error={query.error} retry={() => void query.refetch()} />
      {mine?.homes.length === 0 && (
        <Card>
          <Heading>{m.visitors.none}</Heading>
          <Words>{m.visitors.noneHelp}</Words>
        </Card>
      )}
      <AtTheGate />
      <HelperQuestions />
      {others.length > 0 && (
        <Card>
          <Heading>{m.visitors.now}</Heading>
          {others.map((visit, place) => (
            <OneVisit key={visit.id} visit={visit} first={place === 0} />
          ))}
        </Card>
      )}
      {mine && mine.homes.length > 0 && (
        <>
          <Expected homes={mine.homes} passes={mine.passes} />
          <DailyHelp />
          <Deliveries homes={mine.homes} />
          <Past />
        </>
      )}
    </Screen>
  );
}

/** Whoever waits for an answer now. It stands on top of the first screen too. */
export function AtTheGate() {
  const waiting = useMyVisitors().data?.open.filter(asks) ?? [];
  return waiting.map((visit) => <Question key={visit.id} visit={visit} />);
}

function Question({ visit }: { visit: Visit }) {
  const answer = useChange<unknown, Schemas["GateAnswer"]>((given) => (api, path) =>
    api.POST(`${S}/visits/{visit_id}/answer`, {
      params: { path: { ...path, visit_id: visit.id } },
      body: { answer: given },
    }),
  );
  const who = visitorName(visit);
  const give = (given: Schemas["GateAnswer"]) => ({
    busy: answer.isPending,
    onPress: () => answer.mutate(given),
  });
  return (
    <Card>
      <Badge tone="warn">{m.visitKind[visit.kind]}</Badge>
      <View style={{ height: 8 }} />
      <Heading>{m.visitors.atGate(who)}</Heading>
      <Words>
        {[visit.unit_label, m.visitors.people(visit.people_count), visit.gate, m.visitors.since(formatTime(visit.arrived_at))]
          .filter(Boolean)
          .join(", ")}
      </Words>
      {visit.vehicle_number && <Plate>{visit.vehicle_number}</Plate>}
      {visit.status === "unanswered" && <Quiet>{m.visitors.late}</Quiet>}
      <Failure error={answer.error} />
      <Button title={m.visitors.letIn} label={`${m.visitors.letIn}: ${who}`} look="main" big {...give("let_in")} />
      {visit.kind === "delivery" && (
        <Button title={m.visitors.leave} label={`${m.visitors.leave}: ${who}`} big {...give("leave_at_gate")} />
      )}
      <Button title={m.visitors.refuse} label={`${m.visitors.refuse}: ${who}`} look="danger" big {...give("refuse")} />
    </Card>
  );
}

function OneVisit({ visit, first }: { visit: Visit; first: boolean }) {
  return (
    <Line
      first={first}
      title={visitorName(visit)}
      below={[
        formatNear(visit.entered_at ?? visit.arrived_at),
        visit.basis &&
          (visit.answered_by ? m.visitors.answeredBy(visit.answered_by) : m.entryBasis[visit.basis]),
      ]
        .filter(Boolean)
        .join("\n")}
      end={<Badge tone={VISIT_TONES[visit.status]}>{m.visitStatus[visit.status]}</Badge>}
    />
  );
}

/** When a pass works. A whole day has no times, and an end on another day is named with its day. */
export function passTime({ valid_from, valid_until }: { valid_from: string; valid_until: string }): string {
  const [from, until] = [Date.parse(valid_from), Date.parse(valid_until)];
  const day = nearDay(valid_from);
  const sameDay = today(new Date(from)) === today(new Date(until - 1));
  if (sameDay && until - from >= 86_400_000) return m.visitors.allDay(day);
  return `${day}, ${m.visitors.span(formatTime(valid_from), sameDay ? formatTime(valid_until) : formatNear(valid_until))}`;
}

function Expected({ homes, passes }: { homes: Home[]; passes: Pass[] }) {
  const [step, setStep] = useState<"add" | { cancel: Pass } | null>(null);
  const [made, setMade] = useState<Pass | null>(null);
  const societyId = useSocietyId();
  const society = useMySocieties().data?.items.find((one) => one.society_id === societyId)?.name ?? "";
  const cancel = useChange<unknown, string>(
    (pass_id) => (api, path) =>
      api.POST(`${S}/visitor-passes/{pass_id}/cancel`, { params: { path: { ...path, pass_id } } }),
    () => setStep(null),
  );
  const share = (pass: Pass) =>
    // A browser without sharing refuses. The code is on the screen all the same.
    void Share.share({ message: m.visitors.message(pass.code, pass.unit_label, society, passTime(pass)) }).catch(() => {});
  const shareButton = (pass: Pass) => (
    <LinkButton
      title={m.visitors.share}
      label={`${m.visitors.share}: ${pass.visitor_name}`}
      onPress={() => share(pass)}
    />
  );
  return (
    <Card>
      <Heading>{m.visitors.expected}</Heading>
      {passes.length === 0 && <Quiet>{m.visitors.expectedNone}</Quiet>}
      {passes.map((pass, place) => (
        <View key={pass.id}>
          <Line
            first={place === 0}
            title={pass.visitor_name}
            below={[
              passTime(pass),
              [
                homes.length > 1 && pass.unit_label,
                pass.admitted > 0
                  ? m.visitors.cameIn(pass.admitted, pass.people_count)
                  : m.visitors.people(pass.people_count),
                pass.vehicle_number,
              ]
                .filter(Boolean)
                .join(", "),
            ].join("\n")}
            end={<Plate>{pass.code}</Plate>}
          />
          <View style={{ flexDirection: "row", justifyContent: "flex-end", gap: 24 }}>
            {shareButton(pass)}
            <LinkButton
              title={m.visitors.cancel}
              label={m.visitors.cancelOne(pass.visitor_name)}
              onPress={() => setStep({ cancel: pass })}
            />
          </View>
        </View>
      ))}
      <Button title={m.visitors.expect} look="main" onPress={() => setStep("add")} />
      {step === "add" && (
        <NewPass
          homes={homes}
          close={() => setStep(null)}
          done={(pass) => {
            setStep(null);
            setMade(pass);
          }}
        />
      )}
      {made && (
        <Sheet title={made.visitor_name} close={() => setMade(null)} closing={m.common.done}>
          <Quiet>{m.visitors.code}</Quiet>
          <Figure>{made.code}</Figure>
          <Words>{m.visitors.codeHelp}</Words>
          <Words>{passTime(made)}</Words>
          <Button title={m.visitors.share} look="main" onPress={() => share(made)} />
        </Sheet>
      )}
      {step !== null && step !== "add" && (
        <Sheet title={m.visitors.cancelAsk(step.cancel.visitor_name)} close={() => setStep(null)} closing={m.common.back}>
          <Words>{m.visitors.cancelHelp}</Words>
          <Failure error={cancel.error} />
          <Button
            title={m.visitors.cancelOne(step.cancel.visitor_name)}
            look="danger"
            busy={cancel.isPending}
            onPress={() => cancel.mutate(step.cancel.id)}
          />
        </Sheet>
      )}
    </Card>
  );
}

const PARTS = { any: [0, 24], morning: [6, 12], afternoon: [12, 17], evening: [17, 23] } as const;
type Part = keyof typeof PARTS;

/** A part of a day in India, which has no summer time. */
export function spanOf(day: string, part: Part): { valid_from: string; valid_until: string } {
  const midnight = Date.parse(`${day}T00:00:00+05:30`);
  const [from, until] = PARTS[part].map((hour) => new Date(midnight + hour * 3_600_000).toISOString());
  return { valid_from: from!, valid_until: until! };
}

const stillToCome = (day: string, now: Date) =>
  Object.fromEntries(
    Object.entries(m.visitors.times).filter(([part]) => new Date(spanOf(day, part as Part).valid_until) > now),
  ) as Partial<Record<Part, string>>;

function NewPass({ homes, close, done }: { homes: Home[]; close: () => void; done: (pass: Pass) => void }) {
  const [now] = useState(() => new Date());
  const days = [today(now), today(new Date(now.getTime() + 86_400_000))] as const;
  const [home, setHome] = useState(homes[0]!.occupancy_id);
  const [kind, setKind] = useState<Pass["kind"]>("guest");
  const [name, setName] = useState("");
  const [count, setCount] = useState(1);
  const [plate, setPlate] = useState("");
  const [near, setNear] = useState<"today" | "tomorrow" | "other">("today");
  const [other, setOther] = useState("");
  const [part, setPart] = useState<Part>("any");
  const day = near === "today" ? days[0] : near === "tomorrow" ? days[1] : other;
  const whole = /^\d{4}-\d\d-\d\d$/.test(day) && !Number.isNaN(Date.parse(`${day}T00:00:00+05:30`));
  const parts = near === "today" ? stillToCome(days[0], now) : m.visitors.times;
  const [noDay, setNoDay] = useState(false);
  const add = useChange<Pass>(
    () => (api, path) =>
      api.POST(`${S}/occupancies/{occupancy_id}/visitor-passes`, {
        params: { path: { ...path, occupancy_id: home } },
        body: {
          kind,
          visitor_name: name.trim(),
          people_count: count,
          vehicle_number: plate.trim() || null,
          ...spanOf(day, part in parts ? part : "any"),
        },
      }),
    done,
  );
  const errors = fieldErrors(add.error);
  const { emergency: _never, ...kinds } = m.visitKind;
  return (
    <Sheet title={m.visitors.expect} close={close}>
      <Failure error={add.error} />
      {homes.length > 1 && (
        <Choice
          label={m.visitors.home}
          options={Object.fromEntries(homes.map((one) => [one.occupancy_id, one.unit_label]))}
          value={home}
          change={setHome}
        />
      )}
      <Choice label={m.visitors.kind} options={kinds} value={kind} change={setKind} />
      <Field label={m.visitors.name} value={name} onChangeText={setName} maxLength={120} error={errors.visitor_name} />
      <Count
        label={m.visitors.count}
        value={count}
        change={setCount}
        fewer={m.visitors.fewer}
        more={m.visitors.more}
      />
      <Choice
        label={m.visitors.day}
        options={{ today: m.near.today, tomorrow: m.near.tomorrow, other: m.visitors.otherDay }}
        value={near}
        change={setNear}
      />
      {near === "other" && (
        <DayField
          label={m.visitors.date}
          value={other}
          change={setOther}
          error={noDay && !whole ? "date_needed" : (errors.valid_until ?? errors.valid_from)}
        />
      )}
      <Choice label={m.visitors.time} options={parts} value={part in parts ? part : "any"} change={setPart} />
      <Field
        label={m.visitors.plate}
        help={m.visitors.optional}
        value={plate}
        onChangeText={setPlate}
        placeholder="MH 12 AB 1234"
        autoCapitalize="characters"
        autoCorrect={false}
        maxLength={16}
        error={errors.vehicle_number}
      />
      <Button
        title={m.common.save}
        look="main"
        busy={add.isPending}
        onPress={() => (whole ? add.mutate() : setNoDay(true))}
      />
    </Sheet>
  );
}

function Deliveries({ homes }: { homes: Home[] }) {
  const save = useChange<unknown, { home: string; choice: Schemas["DeliveryChoice"] }>(({ home, choice }) => (api, path) =>
    api.PUT(`${S}/occupancies/{occupancy_id}/delivery-choice`, {
      params: { path: { ...path, occupancy_id: home } },
      body: { choice },
    }),
  );
  return (
    <Card>
      <Heading>{m.visitors.deliveries}</Heading>
      <Quiet>{m.visitors.deliveriesHelp}</Quiet>
      <Failure error={save.error} />
      {homes.map((home) => (
        <Choice
          key={home.occupancy_id}
          label={homes.length > 1 ? m.visitors.deliveriesFor(home.unit_label) : m.visitors.deliveries}
          hidden={homes.length === 1}
          options={m.deliveries}
          value={save.isPending && save.variables.home === home.occupancy_id ? save.variables.choice : home.deliveries}
          change={(choice) => save.mutate({ home: home.occupancy_id, choice })}
        />
      ))}
    </Card>
  );
}

function Past() {
  const query = usePages(["my-visits"], (cursor) => (api, path) =>
    api.GET(`${S}/my-visits`, { params: { path, query: { limit: 5, ...(cursor ? { cursor } : {}) } } }),
  );
  return (
    <Card>
      <Heading>{m.visitors.past}</Heading>
      <Failure error={query.error} retry={() => void query.refetch()} />
      {query.rows?.length === 0 && <Quiet>{m.visitors.pastNone}</Quiet>}
      {query.rows?.map((visit, place) => (
        <OneVisit key={visit.id} visit={visit} first={place === 0} />
      ))}
      {query.hasNextPage && (
        <Button
          title={m.visitors.pastMore}
          busy={query.isFetchingNextPage}
          onPress={() => void query.fetchNextPage()}
        />
      )}
    </Card>
  );
}
