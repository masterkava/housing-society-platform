import type { Schemas } from "@hsp/api-client";
import { colours } from "@hsp/design-tokens";
import {
  ApiError,
  fieldErrors,
  formatDay,
  formatNear,
  formatTime,
  monthAfter,
  monthShape,
  spanName,
  today,
  weekdays,
} from "@hsp/domain";
import { S, useChange, useMySocieties, useRead, useSocietyId } from "@hsp/society-client";
import { useRouter } from "expo-router";
import { useState } from "react";
import { Share, StyleSheet, Switch, View } from "react-native";

import {
  Badge,
  Button,
  Card,
  Choice,
  Failure,
  Field,
  Figure,
  FONT,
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
  Text,
  Title,
  Words,
} from "../components/ui";
import { m } from "../i18n";
import { Back } from "./back";

type Helper = Schemas["MyHelperView"];
type Home = Schemas["HelperHomeView"];
type Stay = Schemas["HelperStayView"];

/** Slower than the question at the gate: nobody stands and waits. */
const OFTEN = 30_000;

const useMyHelpers = () =>
  useRead(["my-helpers"], (api, path) => api.GET(`${S}/my-helpers`, { params: { path } }), true, OFTEN);

/** What the office wrote down for this home, until somebody answers. It stands on the first screen, too. */
export function HelperQuestions() {
  const asked = useMyHelpers().data?.helpers.filter((one) => one.status === "proposed") ?? [];
  return asked.map((helper) => <Question key={helper.id} helper={helper} />);
}

function Question({ helper }: { helper: Helper }) {
  const answer = useChange<unknown, boolean>((works_here) => (api, path) =>
    api.POST(`${S}/helper-links/{link_id}/answer`, {
      params: { path: { ...path, link_id: helper.id } },
      body: { works_here },
    }),
  );
  const give = (yes: boolean) => ({ busy: answer.isPending, onPress: () => answer.mutate(yes) });
  return (
    <Card>
      <Heading>{m.helpers.ask(helper.name)}</Heading>
      <Words>{m.helpers.askHelp(m.helperKind[helper.kind], helper.unit_label)}</Words>
      <Failure error={answer.error} />
      <Button title={m.helpers.yes} label={`${m.helpers.yes}: ${helper.name}`} look="main" {...give(true)} />
      <Button title={m.helpers.no} label={`${m.helpers.no}: ${helper.name}`} {...give(false)} />
    </Card>
  );
}

const isHere = (stay: Stay | null) => stay !== null && !stay.left_at && !stay.exit_missed;

function lately(helper: Helper): string {
  const { latest } = helper;
  if (!latest) return m.helpers.never;
  if (latest.left_at) return m.helpers.left(formatNear(latest.left_at));
  return (latest.exit_missed ? m.helpers.missed : m.helpers.here)(formatNear(latest.entered_at));
}

export function DailyHelp() {
  const query = useMyHelpers();
  const router = useRouter();
  const societyId = useSocietyId();
  const [adding, setAdding] = useState(false);
  const [made, setMade] = useState<Helper | null>(null);
  const homes = query.data?.homes ?? [];
  const helpers = query.data?.helpers.filter((one) => one.status !== "proposed") ?? [];
  return (
    <Card>
      <Heading>{m.helpers.title}</Heading>
      {query.isPending && <Loading />}
      <Failure error={query.error} retry={() => void query.refetch()} />
      {query.data && helpers.length === 0 && <Quiet>{m.helpers.none}</Quiet>}
      {helpers.map((helper, place) => (
        <LinkLine
          key={helper.id}
          first={place === 0}
          label={m.helpers.open(helper.name)}
          title={helper.name}
          below={[
            [m.helperKind[helper.kind], homes.length > 1 && helper.unit_label].filter(Boolean).join(", "),
            helper.until ? m.helpers.ended(formatDay(helper.until)) : lately(helper),
          ].join("\n")}
          end={
            isHere(helper.latest) && !helper.until ? (
              <Badge tone="good">{m.gate.tabs.inside}</Badge>
            ) : (
              <Quiet>›</Quiet>
            )
          }
          onPress={() =>
            router.navigate({ pathname: "/s/[societyId]/helpers/[linkId]", params: { societyId, linkId: helper.id } })
          }
        />
      ))}
      {homes.length > 0 && <Button title={m.helpers.add} onPress={() => setAdding(true)} />}
      {adding && (
        <AddHelper
          homes={homes}
          close={() => setAdding(false)}
          done={(helper) => {
            setAdding(false);
            setMade(helper);
          }}
        />
      )}
      {made && (
        <Sheet title={m.helpers.numberOf(made.name)} close={() => setMade(null)} closing={m.common.done}>
          <Figure>{made.number}</Figure>
          <Words>{m.helpers.numberUse}</Words>
          <ShareNumber helper={made} />
        </Sheet>
      )}
    </Card>
  );
}

function ShareNumber({ helper }: { helper: Helper }) {
  const societyId = useSocietyId();
  const society = useMySocieties().data?.items.find((one) => one.society_id === societyId)?.name ?? "";
  return (
    <Button
      title={m.helpers.share}
      onPress={() =>
        // A browser without sharing refuses. The number is on the screen all the same.
        void Share.share({ message: m.helpers.message(helper.name, helper.number, society) }).catch(() => {})
      }
    />
  );
}

function AddHelper(props: { homes: Home[]; close: () => void; done: (helper: Helper) => void }) {
  const { homes, close, done } = props;
  const [home, setHome] = useState(homes[0]!.occupancy_id);
  const [way, setWay] = useState<"fresh" | "known">("fresh");
  const [name, setName] = useState("");
  const [kind, setKind] = useState<Helper["kind"]>("maid");
  const [number, setNumber] = useState("");
  const [found, setFound] = useState<Schemas["FoundHelper"] | null>(null);
  const check = useChange<Schemas["FoundHelper"]>(
    () => (api, path) => api.POST(`${S}/helper-checks`, { params: { path }, body: { number } }),
    setFound,
  );
  const add = useChange<Helper>(
    () => (api, society) => {
      const path = { ...society, occupancy_id: home };
      return way === "known"
        ? api.POST(`${S}/occupancies/{occupancy_id}/helper-links`, { params: { path }, body: { number } })
        : api.POST(`${S}/occupancies/{occupancy_id}/helpers`, { params: { path }, body: { name: name.trim(), kind } });
    },
    done,
  );
  const unknown = check.error instanceof ApiError && check.error.code === "resource.not_found";
  const save = <Button title={m.common.add} look="main" busy={add.isPending} onPress={() => add.mutate()} />;
  return (
    <Sheet title={m.helpers.add} close={close}>
      <Failure error={add.error} />
      {homes.length > 1 && (
        <Choice
          label={m.helpers.home}
          options={Object.fromEntries(homes.map((one) => [one.occupancy_id, one.unit_label]))}
          value={home}
          change={setHome}
        />
      )}
      <Choice
        label={m.helpers.who}
        options={{ fresh: m.helpers.fresh, known: m.helpers.known }}
        value={way}
        change={(chosen) => {
          setWay(chosen);
          add.reset();
        }}
      />
      {way === "fresh" ? (
        <>
          <Field
            label={m.helpers.name}
            value={name}
            onChangeText={setName}
            maxLength={100}
            error={fieldErrors(add.error).name}
          />
          <Choice label={m.helpers.kind} options={m.helperKind} value={kind} change={setKind} />
          {save}
        </>
      ) : (
        <>
          <Field
            label={m.helpers.number}
            help={m.helpers.numberHelp}
            value={number}
            onChangeText={(typed) => {
              setNumber(typed.replace(/\D/g, "").slice(0, 5));
              setFound(null);
              check.reset();
            }}
            inputMode="numeric"
            autoComplete="off"
            maxLength={5}
            error={fieldErrors(check.error).number}
          />
          {unknown ? <Notice tone="bad">{m.helpers.unknown}</Notice> : <Failure error={check.error} />}
          {found ? (
            <>
              <View style={{ height: 12 }} />
              <Strong>{m.helpers.isIt(found.name, m.helperKind[found.kind])}</Strong>
              {save}
            </>
          ) : (
            <Button title={m.helpers.find} look="main" busy={check.isPending} onPress={() => check.mutate()} />
          )}
        </>
      )}
    </Sheet>
  );
}

// One of them: the days, and what the home decided

export function OneHelper({ linkId }: { linkId: string }) {
  const now = `${today().slice(0, 7)}-01`;
  const [first, setFirst] = useState(now);
  const [stopping, setStopping] = useState(false);
  const month = first.slice(0, 7);
  const query = useRead(
    ["helper-month", linkId, month],
    (api, path) =>
      api.GET(`${S}/helper-links/{link_id}/attendance`, {
        params: { path: { ...path, link_id: linkId }, query: { month } },
      }),
    true,
    OFTEN,
  );
  // The name stays while another month is loaded.
  const known = useMyHelpers().data?.helpers.find((one) => one.id === linkId);
  const helper = query.data?.helper ?? known;
  const tell = useChange<unknown, boolean>((wanted) => (api, path) =>
    api.PUT(`${S}/helper-links/{link_id}/messages`, {
      params: { path: { ...path, link_id: linkId } },
      body: { tell: wanted },
    }),
  );
  const stop = useChange<unknown>(
    () => (api, path) => api.POST(`${S}/helper-links/{link_id}/end`, { params: { path: { ...path, link_id: linkId } } }),
    () => setStopping(false),
  );
  const days = query.data?.days ?? [];
  const begins = helper?.since ? today(new Date(helper.since)).slice(0, 7) : month;
  return (
    <Screen>
      <Back to="visitors" />
      {helper && (
        <>
          <Title>{helper.name}</Title>
          <Quiet>
            {[m.helperKind[helper.kind], helper.unit_label, helper.until && m.helpers.ended(formatDay(helper.until))]
              .filter(Boolean)
              .join(", ")}
          </Quiet>
          {!helper.until && <Words>{lately(helper)}</Words>}
        </>
      )}
      <Card>
        <Heading>{spanName(first)}</Heading>
        <View style={s.months}>
          {month > begins ? (
            <LinkButton title={`‹ ${m.helpers.earlier}`} label={m.helpers.earlier} onPress={() => setFirst(monthAfter(first, -1))} />
          ) : (
            <View />
          )}
          {first < now && (
            <LinkButton title={`${m.helpers.later} ›`} label={m.helpers.later} onPress={() => setFirst(monthAfter(first, 1))} />
          )}
        </View>
        {query.isPending && <Loading />}
        <Failure error={query.error} retry={() => void query.refetch()} />
        {query.data && (
          <>
            <Strong>{days.length > 0 ? m.helpers.days(days.length) : m.helpers.noDays}</Strong>
            <Calendar month={month} came={new Set(days.map((one) => one.day))} />
            {days.toReversed().map((one, place) => (
              <Line key={one.day} first={place === 0} title={formatDay(one.day)} below={one.stays.map(stayed).join("\n")} />
            ))}
            {days.length > 0 && <Quiet>{m.helpers.gateTimes}</Quiet>}
          </>
        )}
      </Card>
      {helper?.status === "active" && (
        <>
          <Card>
            <Failure error={tell.error} />
            <Line
              first
              title={m.helpers.tell}
              below={m.helpers.tellHelp}
              end={
                <Switch
                  aria-label={m.helpers.tell}
                  accessibilityLabel={m.helpers.tell}
                  value={tell.isPending ? tell.variables : helper.tell}
                  onValueChange={(wanted) => tell.mutate(wanted)}
                  trackColor={{ true: colours.good, false: "#8d847d" }}
                  thumbColor="#fff"
                />
              }
            />
          </Card>
          <Card>
            <Line first title={m.helpers.number} below={m.helpers.numberUse} end={<Plate>{helper.number}</Plate>} />
            <ShareNumber helper={helper} />
          </Card>
          <Button title={m.helpers.stop(helper.name)} look="danger" onPress={() => setStopping(true)} />
        </>
      )}
      {stopping && helper && (
        <Sheet title={m.helpers.stopAsk(helper.name)} close={() => setStopping(false)} closing={m.common.back}>
          <Words>{m.helpers.stopHelp}</Words>
          <Failure error={stop.error} />
          <Button title={m.helpers.stop(helper.name)} look="danger" busy={stop.isPending} onPress={() => stop.mutate()} />
        </Sheet>
      )}
    </Screen>
  );
}

function stayed({ entered_at, left_at, exit_missed }: Stay): string {
  const from = formatTime(entered_at);
  // Somebody who stays overnight leaves on another day.
  if (left_at) {
    const sameDay = today(new Date(entered_at)) === today(new Date(left_at));
    return m.helpers.span(from, sameDay ? formatTime(left_at) : formatNear(left_at));
  }
  return (exit_missed ? m.helpers.noExit : m.helpers.still)(from);
}

/** The month at a glance. The list below says the same in words, so a screen reader skips this. */
function Calendar({ month, came }: { month: string; came: Set<string> }) {
  const { before, days } = monthShape(month);
  const cells = [
    ...Array.from({ length: before }, () => null),
    ...Array.from({ length: days }, (_, place) => String(place + 1).padStart(2, "0")),
  ];
  return (
    <View style={s.calendar} aria-hidden>
      {weekdays().map((name) => (
        <View key={name} style={s.cell}>
          <Text style={s.weekday} numberOfLines={1}>
            {name}
          </Text>
        </View>
      ))}
      {cells.map((day, place) => {
        const there = day !== null && came.has(`${month}-${day}`);
        return (
          <View key={day ?? `before-${place}`} style={s.cell}>
            {day && (
              <View style={[s.day, there && s.came]}>
                <Text style={[s.number, there && s.cameNumber]}>{Number(day)}</Text>
              </View>
            )}
          </View>
        );
      })}
    </View>
  );
}

const s = StyleSheet.create({
  months: { flexDirection: "row", justifyContent: "space-between", flexWrap: "wrap", columnGap: 16 },
  calendar: { flexDirection: "row", flexWrap: "wrap", marginVertical: 12 },
  cell: { width: `${100 / 7}%`, alignItems: "center", paddingVertical: 3 },
  weekday: { fontFamily: FONT.strong, fontSize: 12, color: colours.quiet },
  day: { minWidth: 36, height: 36, borderRadius: 18, alignItems: "center", justifyContent: "center" },
  came: { backgroundColor: colours.good },
  number: { fontFamily: FONT.plain, fontSize: 15, color: colours.ink },
  cameNumber: { fontFamily: FONT.heavy, color: "#fff" },
});
