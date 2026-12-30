import type { Schemas } from "@hsp/api-client";
import { formatNear, formatTime, today } from "@hsp/domain";
import { S, useChange, useRead, useSocietyId } from "@hsp/society-client";
import { useDeferredValue, useRef, useState } from "react";
import { View } from "react-native";

import { Button, Card, Failure, Field, Heading, Line, Loading, Notice, Quiet, Screen, Sheet, Strong, Title, Words } from "../components/ui";
import { m } from "../i18n";
import { useTapKey } from "../services/tap-key";
import { useGateId } from "./gate";
import { Emergencies } from "./notices";
import { SocietyName } from "./societies";

type Helper = Schemas["GateHelperView"];
type Step = { helper: Helper; to: "enter" | "leave"; seen?: boolean };

/** Another gate may let somebody in or out, too. */
const OFTEN = 10_000;

export function GateHelpers() {
  const gate_id = useGateId();
  const keyFor = useTapKey();
  const turn = useRef(0);
  const [text, setText] = useState("");
  const [old, setOld] = useState<Helper | null>(null);
  const q = useDeferredValue(text.trim());
  const query = useRead(
    ["gate-helpers", q],
    (api, path) => api.GET(`${S}/gate/helpers`, { params: { path, query: q ? { q } : {} } }),
    true,
    OFTEN,
  );
  const move = useChange<unknown, Step>(
    ({ helper, to, seen = true }) => {
      const pathOf = (path: { society_id: string }) => ({ ...path, helper_id: helper.id });
      if (to === "leave")
        return (api, path) =>
          api.POST(`${S}/gate/helpers/{helper_id}/leave`, { params: { path: pathOf(path) }, body: { seen } });
      const body = { gate_id };
      // A tap that has to be sent again is one visit. Once it is saved, the next one is another.
      const key = keyFor({ ...body, helper: helper.id, turn: turn.current });
      return (api, path) =>
        api.POST(`${S}/gate/helpers/{helper_id}/enter`, {
          params: { path: pathOf(path), header: { "idempotency-key": key } },
          body,
        });
    },
    () => {
      turn.current += 1;
      setOld(null);
      // Ready for the next one in the queue.
      setText("");
    },
  );
  const board = query.data;
  const busy = (helper: Helper) => move.isPending && move.variables.helper.id === helper.id;
  const missing = (helper: Helper) => today(new Date(helper.entered_at!)) !== today(new Date(board!.now));
  const describe = (helper: Helper, when: string | null) =>
    [
      [m.helperKind[helper.kind], helper.number].join(", "),
      helper.flats.join("; ") || m.gateHelp.noFlat,
      when,
    ]
      .filter(Boolean)
      .join("\n");
  return (
    <Screen>
      <SocietyName societyId={useSocietyId()} />
      <Emergencies />
      <Title>{m.helpers.title}</Title>
      {query.isError && board && <Notice tone="bad">{m.gate.stale(formatTime(board.now))}</Notice>}
      <Card>
        <Field
          label={m.gateHelp.search}
          value={text}
          onChangeText={setText}
          autoCorrect={false}
          autoComplete="off"
          maxLength={40}
        />
      </Card>
      {!old && <Failure error={move.error} />}
      {query.isPending && <Loading />}
      {query.isError && !board && <Failure error={query.error} retry={() => void query.refetch()} />}
      {board && board.inside.length === 0 && board.others.length === 0 && (
        <Card>
          <Strong>{m.gateHelp.none}</Strong>
          <Quiet>{m.gateHelp.noneHelp}</Quiet>
        </Card>
      )}
      {board && board.others.length > 0 && (
        <Card>
          <Heading>{m.gateHelp.others}</Heading>
          {board.others.map((helper, place) => (
            <Line
              key={helper.id}
              first={place === 0}
              title={helper.name}
              below={describe(helper, helper.left_at && m.gateHelp.leftAt(formatTime(helper.left_at)))}
              end={
                <Tap
                  title={m.gateHelp.enter}
                  label={m.gateHelp.enterOne(helper.name)}
                  main
                  busy={busy(helper)}
                  onPress={() => move.mutate({ helper, to: "enter" })}
                />
              }
            />
          ))}
          {board.more && <Words>{m.gateHelp.more}</Words>}
        </Card>
      )}
      {board && board.inside.length > 0 && (
        <Card>
          <Heading>{`${m.gateHelp.inside}: ${board.inside.length}`}</Heading>
          {board.inside.map((helper, place) => (
            <Line
              key={helper.id}
              first={place === 0}
              title={helper.name}
              below={describe(helper, m.gateHelp.since(formatNear(helper.entered_at!, new Date(board.now))))}
              end={
                missing(helper) ? (
                  <Tap title={m.gateHelp.old} label={m.gateHelp.oldOne(helper.name)} onPress={() => setOld(helper)} />
                ) : (
                  <Tap
                    title={m.gateHelp.leave}
                    label={m.gateHelp.leaveOne(helper.name)}
                    busy={busy(helper)}
                    onPress={() => move.mutate({ helper, to: "leave" })}
                  />
                )
              }
            />
          ))}
        </Card>
      )}
      {old && (
        <Sheet title={old.name} close={() => setOld(null)}>
          <Words>{m.gateHelp.oldHelp(formatNear(old.entered_at!))}</Words>
          <Failure error={move.error} />
          {old.flats.length > 0 && (
            <Button
              title={m.gateHelp.again}
              look="main"
              big
              busy={move.isPending}
              onPress={() => move.mutate({ helper: old, to: "enter" })}
            />
          )}
          <Button title={m.gateHelp.goes} big busy={move.isPending} onPress={() => move.mutate({ helper: old, to: "leave" })} />
          <Button
            title={m.gateHelp.before}
            big
            busy={move.isPending}
            onPress={() => move.mutate({ helper: old, to: "leave", seen: false })}
          />
        </Sheet>
      )}
    </Screen>
  );
}

/** One tap at the end of a line, large enough for somebody who looks at a queue. */
const Tap = ({ main = false, ...rest }: { title: string; label: string; main?: boolean; busy?: boolean; onPress: () => void }) => (
  <View style={{ marginTop: -10 }}>
    <Button {...rest} look={main ? "main" : "plain"} />
  </View>
);
