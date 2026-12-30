import type { Schemas } from "@hsp/api-client";
import { ApiError, fieldErrors, formatNear, formatTime } from "@hsp/domain";
import { S, useChange, useRead, useSession, useSocietyId } from "@hsp/society-client";
import { useRouter } from "expo-router";
import { createContext, type ReactNode, use, useDeferredValue, useState } from "react";
import { View } from "react-native";

import {
  Badge,
  Button,
  Card,
  Choice,
  Count,
  Failure,
  Field,
  Heading,
  Line,
  LinkButton,
  LinkLine,
  Loading,
  Notice,
  Plate,
  Quiet,
  Screen,
  Sheet,
  Strong,
  Title,
  Words,
} from "../components/ui";
import { m } from "../i18n";
import { useTapKey } from "../services/tap-key";
import { useHomes } from "./homes";
import { Emergencies } from "./notices";
import { Preferences } from "./preferences";
import { SocietyName } from "./societies";
import { passTime, VISIT_TONES, visitorName } from "./visitors";

type Visit = Schemas["GateVisitView"];
type Expected = Schemas["GatePassView"];
type Flat = Schemas["GateFlatView"];
type Kind = Schemas["VisitKind"];
type Move = Schemas["VisitMove"]["to"];

/** Somebody stands there and waits, so an answer has to show quickly. */
const OFTEN = 4_000;

const useBoard = () => useRead(["gate"], (api, path) => api.GET(`${S}/gate`, { params: { path } }), true, OFTEN);

const Place = createContext<{ chosen: string | null; choose: (id: string) => void }>({
  chosen: null,
  choose: () => {},
});

/** The gate that this phone stands at. The next guard chooses again. */
export function GatePlace({ children }: { children: ReactNode }) {
  const [chosen, choose] = useState<string | null>(null);
  return <Place value={{ chosen, choose }}>{children}</Place>;
}

/** The only gate, or the one that was chosen. */
export function useGateId(): string | null {
  const { chosen } = use(Place);
  const gates = useBoard().data?.gates ?? [];
  if (gates.length === 1) return gates[0]!.id;
  return gates.some((gate) => gate.id === chosen) ? chosen : null;
}

const flatOf = (one: { building: string | null; unit_label: string | null }) =>
  one.unit_label ? [one.unit_label, one.building].filter(Boolean).join(", ") : m.gate.societyShort;

function GateScreen({ title, children }: { title: string; children: (board: Schemas["GateBoard"]) => ReactNode }) {
  const query = useBoard();
  return (
    <Screen>
      <SocietyName societyId={useSocietyId()} />
      <Emergencies />
      <Title>{title}</Title>
      {query.isPending && <Loading />}
      {query.isError && !query.data && <Failure error={query.error} retry={() => void query.refetch()} />}
      {query.isError && query.data && <Notice tone="bad">{m.gate.stale(formatTime(query.data.now))}</Notice>}
      {query.data && children(query.data)}
    </Screen>
  );
}

function useMove(done?: () => void) {
  return useChange<unknown, { visit: Visit; to: Move; reason?: string }>(
    ({ visit, to, reason }) => (api, path) =>
      api.POST(`${S}/gate/visits/{visit_id}/move`, {
        params: { path: { ...path, visit_id: visit.id } },
        body: { to, reason: reason ?? null },
      }),
    done,
  );
}

// Who waits now

/** What the guard can act on comes first. */
const ORDER = ["approved", "keep_parcel", "refused", "unanswered", "waiting"];

export function GateNow() {
  const [adding, setAdding] = useState(false);
  const { chosen, choose } = use(Place);
  const collect = useMove();
  return (
    <GateScreen title={m.gate.title}>
      {(board) => {
        const waiting = board.visits
          .filter((visit) => ORDER.includes(visit.status))
          .sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status));
        const parcels = board.visits.filter((visit) => visit.status === "at_gate");
        return (
          <>
            {board.gates.length > 1 && (
              <Card>
                <Choice
                  label={m.gate.where}
                  options={Object.fromEntries(board.gates.map((gate) => [gate.id, gate.name]))}
                  value={chosen ?? ""}
                  change={choose}
                />
              </Card>
            )}
            <Button title={m.gate.add} look="main" big onPress={() => setAdding(true)} />
            {waiting.length === 0 && (
              <Card>
                <Strong>{m.gate.nobody}</Strong>
                <Quiet>{m.gate.nobodyHelp}</Quiet>
              </Card>
            )}
            {waiting.map((visit) => (
              <Waiting key={visit.id} visit={visit} />
            ))}
            {parcels.length > 0 && (
              <Card>
                <Heading>{m.gate.parcels}</Heading>
                <Failure error={collect.error} />
                {parcels.map((visit, place) => (
                  <Line
                    key={visit.id}
                    first={place === 0}
                    title={flatOf(visit)}
                    below={`${visitorName(visit)}, ${formatNear(visit.arrived_at)}`}
                    end={
                      <LinkButton
                        title={m.gate.collected}
                        label={m.gate.collectedBy(`${visitorName(visit)}, ${flatOf(visit)}`)}
                        onPress={() => collect.mutate({ visit, to: "collected" })}
                      />
                    }
                  />
                ))}
              </Card>
            )}
            {adding && <NewVisitor close={() => setAdding(false)} />}
          </>
        );
      }}
    </GateScreen>
  );
}

function Waiting({ visit }: { visit: Visit }) {
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState("");
  const move = useMove(() => setAsking(false));
  const who = visitorName(visit);
  const go = (to: Move) => ({ busy: move.isPending, big: true, onPress: () => move.mutate({ visit, to }) });
  const { status, without_answer } = visit;
  const open = status === "waiting" || status === "unanswered";
  return (
    <Card>
      <Badge tone={VISIT_TONES[status]}>{m.visitStatus[status]}</Badge>
      <View style={{ height: 8 }} />
      <Heading>{flatOf(visit)}</Heading>
      <Strong>{who}</Strong>
      <Quiet>
        {[m.visitKind[visit.kind], m.visitors.people(visit.people_count), m.gate.asked(formatTime(visit.arrived_at))].join(", ")}
      </Quiet>
      {visit.vehicle_number && <Plate>{visit.vehicle_number}</Plate>}
      {status === "unanswered" && (
        <Words>
          {!visit.answer_by
            ? m.gate.noApp
            : [
                m.gate.noAnswer,
                without_answer === "called" && m.gate.callThem,
                without_answer === "supervisor" && m.gate.askSupervisor,
              ]
                .filter(Boolean)
                .join(" ")}
        </Words>
      )}
      {!asking && <Failure error={move.error} />}
      {status === "approved" && (
        <Button title={m.gate.letIn} label={m.gate.letInOne(who)} look="main" {...go("inside")} />
      )}
      {status === "keep_parcel" && <Button title={m.gate.keep} look="main" {...go("at_gate")} />}
      {open && without_answer && (
        <Button title={m.gate[without_answer]} big onPress={() => setAsking(true)} />
      )}
      {status === "unanswered" && visit.kind === "delivery" && <Button title={m.gate.keep} {...go("at_gate")} />}
      <Button
        title={m.gate.gone}
        label={`${m.gate.gone}: ${who}`}
        {...go("gone")}
        look={status === "refused" ? "main" : "plain"}
      />
      {asking && without_answer && (
        <Sheet title={m.gate[without_answer]} close={() => setAsking(false)}>
          <Failure error={move.error} />
          <Field
            label={m.gate.who}
            help={m.gate.whoHelp}
            value={reason}
            onChangeText={setReason}
            error={fieldErrors(move.error).reason}
          />
          <Button
            title={m.gate.letIn}
            label={m.gate.letInOne(who)}
            look="main"
            big
            busy={move.isPending}
            onPress={() => move.mutate({ visit, to: "inside", reason: reason.trim() })}
          />
        </Sheet>
      )}
    </Card>
  );
}

// Somebody arrives

function NewVisitor({ close }: { close: () => void }) {
  const gate_id = useGateId();
  const keyFor = useTapKey();
  const [kind, setKind] = useState<Kind>("guest");
  const [flat, setFlat] = useState<Flat | "society" | null>(null);
  const [household, setHousehold] = useState("");
  const [name, setName] = useState("");
  const [company, setCompany] = useState("");
  const [count, setCount] = useState(1);
  const [plate, setPlate] = useState("");
  const [noFlat, setNoFlat] = useState(false);
  const save = useChange<unknown>(() => {
    const body = {
      kind,
      gate_id,
      unit_id: flat && flat !== "society" ? flat.unit_id : null,
      occupancy_id: household || null,
      visitor_name: name.trim() || null,
      company: (kind !== "guest" && company.trim()) || null,
      people_count: count,
      vehicle_number: plate.trim() || null,
    };
    return (api, path) =>
      api.POST(`${S}/gate/visits`, { params: { path, header: { "idempotency-key": keyFor(body) } }, body });
  }, close);
  const errors = fieldErrors(save.error);
  const atOnce = kind === "emergency" || flat === "society";
  // An emergency does not wait for a flat to be found.
  const ready = flat !== null || kind === "emergency";
  return (
    <Sheet title={m.gate.add} close={close}>
      <Failure error={save.error} />
      <Choice label={m.gate.kind} options={m.visitKind} value={kind} change={setKind} />
      <FlatField
        value={flat}
        missing={noFlat && !ready}
        choose={(chosen) => {
          setFlat(chosen);
          setHousehold("");
        }}
      />
      {flat && flat !== "society" && flat.households.length > 1 && (
        <>
          <Choice
            label={m.gate.household}
            options={Object.fromEntries(flat.households.map((one) => [one.occupancy_id, one.host]))}
            value={household}
            change={setHousehold}
          />
          {errors.occupancy_id && <Notice tone="bad">{m.fields[errors.occupancy_id] ?? m.fields.other}</Notice>}
        </>
      )}
      <Field label={m.gate.name} value={name} onChangeText={setName} maxLength={120} error={errors.visitor_name} />
      {kind !== "guest" && (
        <Field label={m.gate.company[kind]} value={company} onChangeText={setCompany} maxLength={40} error={errors.company} />
      )}
      <Count label={m.visitors.count} value={count} change={setCount} fewer={m.visitors.fewer} more={m.visitors.more} />
      <Field
        label={m.gate.plate}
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
        title={atOnce ? m.gate.record : m.gate.ask}
        look="main"
        big
        busy={save.isPending}
        onPress={() => (ready ? save.mutate() : setNoFlat(true))}
      />
    </Sheet>
  );
}

function FlatField(props: {
  value: Flat | "society" | null;
  choose: (flat: Flat | "society" | null) => void;
  missing: boolean;
}) {
  const { value, choose } = props;
  const [text, setText] = useState("");
  const q = useDeferredValue(text.trim());
  const found = useRead(
    ["gate-flats", q],
    (api, path) => api.GET(`${S}/gate/flats`, { params: { path, query: { q } } }),
    q.length > 0 && value === null,
  );
  const hosts = (flat: Flat) => flat.households.map((one) => one.host).join(", ") || m.gate.empty;
  if (value)
    return (
      <View style={{ marginTop: 12 }}>
        <Line
        first
        title={value === "society" ? m.gate.society : [value.label, value.building].filter(Boolean).join(", ")}
        below={value === "society" ? undefined : hosts(value)}
        end={<LinkButton title={m.gate.change} onPress={() => choose(null)} />}
        />
      </View>
    );
  return (
    <>
      <Field
        label={m.gate.flat}
        help={m.gate.flatHelp}
        value={text}
        onChangeText={setText}
        autoCapitalize="characters"
        autoCorrect={false}
        maxLength={20}
        error={props.missing ? "missing" : undefined}
      />
      <Failure error={found.error} />
      {found.data?.items.length === 0 && <Words>{m.gate.noFlat}</Words>}
      {q.length > 0 &&
        found.data?.items.map((flat) => (
          <LinkLine
            key={flat.unit_id}
            title={[flat.label, flat.building].filter(Boolean).join(", ")}
            below={hosts(flat)}
            label={`${flat.label}, ${hosts(flat)}`}
            onPress={() => choose(flat)}
          />
        ))}
      {!q && <Button title={m.gate.society} onPress={() => choose("society")} />}
    </>
  );
}

// Expected visitors

export function GateExpected() {
  const [code, setCode] = useState("");
  const [entering, setEntering] = useState<Expected | null>(null);
  const check = useChange<Expected>(
    () => (api, path) => api.POST(`${S}/gate/code-checks`, { params: { path }, body: { code } }),
    (pass) => {
      setCode("");
      setEntering(pass);
    },
  );
  const unknown = check.error instanceof ApiError && check.error.code === "resource.not_found";
  return (
    <GateScreen title={m.gate.tabs.expected}>
      {(board) => (
        <>
          <Card>
            <Field
              label={m.gate.code}
              value={code}
              onChangeText={(typed) => setCode(typed.replace(/\D/g, "").slice(0, 6))}
              inputMode="numeric"
              autoComplete="off"
              maxLength={6}
              error={fieldErrors(check.error).code}
            />
            {unknown ? <Notice tone="bad">{m.gate.codeUnknown}</Notice> : <Failure error={check.error} />}
            <Button title={m.gate.check} look="main" big busy={check.isPending} onPress={() => check.mutate()} />
          </Card>
          {board.expected.length === 0 ? (
            <Card>
              <Strong>{m.gate.expectedNone}</Strong>
              <Quiet>{m.gate.expectedHelp}</Quiet>
            </Card>
          ) : (
            <Card>
              {board.expected.map((pass, place) => {
                const early = pass.valid_from > board.now;
                return (
                  <Line
                    key={pass.id}
                    first={place === 0}
                    title={pass.visitor_name}
                    below={[
                      flatOf(pass),
                      [m.gate.left(pass.people_left), pass.vehicle_number].filter(Boolean).join(", "),
                      passTime(pass),
                    ].join("\n")}
                    end={
                      early ? (
                        <Badge tone="plain">{formatNear(pass.valid_from)}</Badge>
                      ) : (
                        <LinkButton
                          title={m.gate.letIn}
                          label={m.gate.letInOne(pass.visitor_name)}
                          onPress={() => setEntering(pass)}
                        />
                      )
                    }
                  />
                );
              })}
            </Card>
          )}
          {entering && <Enter pass={entering} now={board.now} close={() => setEntering(null)} />}
        </>
      )}
    </GateScreen>
  );
}

function Enter({ pass, now, close }: { pass: Expected; now: string; close: () => void }) {
  const gate_id = useGateId();
  const keyFor = useTapKey();
  const [count, setCount] = useState(pass.people_left);
  const [plate, setPlate] = useState(pass.vehicle_number ?? "");
  const enter = useChange<unknown>(() => {
    const body = { gate_id, people_count: count, vehicle_number: plate.trim() || null };
    return (api, path) =>
      api.POST(`${S}/gate/passes/{pass_id}/enter`, {
        params: { path: { ...path, pass_id: pass.id }, header: { "idempotency-key": keyFor(body) } },
        body,
      });
  }, close);
  const errors = fieldErrors(enter.error);
  return (
    <Sheet title={pass.visitor_name} close={close}>
      <Strong>{flatOf(pass)}</Strong>
      {pass.host && <Quiet>{pass.host}</Quiet>}
      {pass.valid_from > now && (
        <Notice tone="warn">{`${m.gate.notYet}: ${formatNear(pass.valid_from)}`}</Notice>
      )}
      <Failure error={enter.error} />
      {pass.people_left > 1 && (
        <Count
          label={m.gate.enter}
          value={count}
          most={pass.people_left}
          change={setCount}
          fewer={m.visitors.fewer}
          more={m.visitors.more}
        />
      )}
      <Field
        label={m.gate.plate}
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
        title={m.gate.letIn}
        label={m.gate.letInOne(pass.visitor_name)}
        look="main"
        big
        busy={enter.isPending}
        onPress={() => enter.mutate()}
      />
    </Sheet>
  );
}

// Who is inside

export function GateInside() {
  const move = useMove();
  return (
    <GateScreen title={m.gate.tabs.inside}>
      {(board) => {
        const inside = board.visits.filter((visit) => visit.status === "inside");
        const over = board.visits.filter((visit) => visit.ended_at);
        return (
          <>
            <Failure error={move.error} />
            <Card>
              {inside.length === 0 && <Strong>{m.gate.insideNone}</Strong>}
              {inside.map((visit, place) => (
                <Line
                  key={visit.id}
                  first={place === 0}
                  title={visitorName(visit)}
                  below={[
                    [flatOf(visit), m.visitors.people(visit.people_count)].join(", "),
                    [visit.vehicle_number, m.visitors.since(formatNear(visit.entered_at ?? visit.arrived_at))]
                      .filter(Boolean)
                      .join(", "),
                  ].join("\n")}
                  end={
                    <LinkButton
                      title={m.gate.leave}
                      label={m.gate.leaveOne(visitorName(visit))}
                      onPress={() => move.mutate({ visit, to: "left" })}
                    />
                  }
                />
              ))}
            </Card>
            {over.length > 0 && (
              <Card>
                <Heading>{m.gate.over}</Heading>
                {over.map((visit, place) => (
                  <Line
                    key={visit.id}
                    first={place === 0}
                    title={visitorName(visit)}
                    below={`${flatOf(visit)}, ${formatNear(visit.ended_at!)}`}
                    end={<Badge tone="plain">{m.visitStatus[visit.status]}</Badge>}
                  />
                ))}
              </Card>
            )}
          </>
        );
      }}
    </GateScreen>
  );
}

// Everything else

export function GateMore() {
  const societyId = useSocietyId();
  const session = useSession();
  const router = useRouter();
  const homes = useHomes().data?.items ?? [];
  const [reporting, setReporting] = useState(false);
  const query = useRead(["gate-incidents"], (api, path) => api.GET(`${S}/gate/incidents`, { params: { path } }));
  return (
    <Screen>
      <SocietyName societyId={societyId} />
      <Title>{m.gate.tabs.more}</Title>
      <Button title={m.gate.report} look="main" big onPress={() => setReporting(true)} />
      <Card>
        <Heading>{m.gate.reports}</Heading>
        {query.isPending && <Loading />}
        <Failure error={query.error} retry={() => void query.refetch()} />
        {query.data?.items.length === 0 && <Quiet>{m.gate.reportsNone}</Quiet>}
        {query.data?.items.map((one, place) => (
          <Line
            key={one.id}
            first={place === 0}
            title={m.incidentKind[one.kind]}
            below={`${one.description}\n${[formatNear(one.reported_at), one.gate, one.reported_by].filter(Boolean).join(", ")}`}
          />
        ))}
      </Card>
      <Button
        title={m.notices.title}
        onPress={() => router.navigate({ pathname: "/s/[societyId]/notices", params: { societyId } })}
      />
      {homes.length > 0 && (
        <Button
          title={m.gate.home}
          onPress={() => router.navigate({ pathname: "/s/[societyId]/home", params: { societyId } })}
        />
      )}
      <Preferences />
      <Button title={m.signIn.out} onPress={() => void session.signOut()} />
      {reporting && <Report close={() => setReporting(false)} />}
    </Screen>
  );
}

function Report({ close }: { close: () => void }) {
  const gate_id = useGateId();
  const keyFor = useTapKey();
  const [kind, setKind] = useState<Schemas["IncidentKind"]>("stranger");
  const [description, setDescription] = useState("");
  const send = useChange<unknown>(() => {
    const body = { kind, gate_id, description: description.trim() };
    return (api, path) =>
      api.POST(`${S}/gate/incidents`, { params: { path, header: { "idempotency-key": keyFor(body) } }, body });
  }, close);
  return (
    <Sheet title={m.gate.report} close={close}>
      <Failure error={send.error} />
      <Choice label={m.gate.what} options={m.incidentKind} value={kind} change={setKind} />
      <Field
        label={m.gate.describe}
        help={m.gate.describeHelp}
        value={description}
        onChangeText={setDescription}
        multiline
        numberOfLines={4}
        maxLength={500}
        error={fieldErrors(send.error).description}
      />
      <Button title={m.gate.send} look="main" big busy={send.isPending} onPress={() => send.mutate()} />
    </Sheet>
  );
}
