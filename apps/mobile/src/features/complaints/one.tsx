import type { Schemas } from "@hsp/api-client";
import { colours } from "@hsp/design-tokens";
import { complaintStep, fieldErrors, formatInstant, whoWorks } from "@hsp/domain";
import { type Call, S, useChange, useComplaintPhotos, useRead } from "@hsp/society-client";
import { useState } from "react";
import { StyleSheet, Switch, View } from "react-native";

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
  Loading,
  Quiet,
  Screen,
  Sheet,
  Strong,
  Title,
  Words,
} from "../../components/ui";
import { m } from "../../i18n";
import { Back } from "../back";
import { placeOf, State } from "./list";
import { PhotoPicker, PhotoRow, usePicked } from "./photos";

type Detail = Schemas["ComplaintView"];
type Step = "confirm" | "reopen" | "withdraw" | "share" | "start" | "hold" | "resolve";

const at = (path: { society_id: string }, row: Detail) => ({ path: { ...path, complaint_id: row.id } });

export function OneComplaint({ complaintId }: { complaintId: string }) {
  const [step, setStep] = useState<Step | null>(null);
  const query = useRead(["complaints", complaintId], (api, path) =>
    api.GET(`${S}/complaints/{complaint_id}`, { params: { path: { ...path, complaint_id: complaintId } } }),
  );
  const row = query.data;
  const count = row?.timeline.reduce((sum, entry) => sum + entry.photos.length, 0) ?? 0;
  const urls = useComplaintPhotos(complaintId, count);
  if (!row)
    return (
      <Screen>
        <Back to="complaints" />
        {query.isPending && <Loading />}
        <Failure error={query.error} retry={() => void query.refetch()} />
      </Screen>
    );
  // The server says what is possible now. The office does the rest in its own app.
  const may = (one: Step) => row.may.includes(one);
  const active = row.status !== "resolved" && row.status !== "closed";
  const asked = row.status === "resolved" && may("confirm");
  const close = () => setStep(null);
  return (
    <Screen>
      <Back to="complaints" />
      <Title>{row.title}</Title>
      <Quiet>{[row.reference, m.complaintCategory[row.category], placeOf(row)].join(" · ")}</Quiet>
      <View style={s.marks}>
        {row.late && <Badge tone="bad">{m.complaintLate}</Badge>}
        {active && row.priority === "urgent" && <Badge tone="warn">{m.complaintPriority.urgent}</Badge>}
        <State row={row} />
      </View>
      {asked && (
        <Card>
          <Heading>{m.complaints.asked}</Heading>
          <Words>{m.complaints.askedHelp}</Words>
          <Button look="main" title={m.complaints.yes} onPress={() => setStep("confirm")} />
          {may("reopen") && <Button title={m.complaints.no} onPress={() => setStep("reopen")} />}
        </Card>
      )}
      {active && (
        <Card>
          <Words>{whoWorks(row) ? m.complaints.worker(whoWorks(row)) : m.complaints.nobody}</Words>
          <Quiet>{(row.late ? m.complaints.wasDue : m.complaints.due)(formatInstant(row.due_at))}</Quiet>
          {row.escalated_at && <Quiet>{m.complaints.late}</Quiet>}
          {may("resolve") && <Button look="main" title={m.complaints.resolve} onPress={() => setStep("resolve")} />}
          {may("start") && <Button title={m.complaints.start} onPress={() => setStep("start")} />}
          {may("hold") && <Button title={m.complaints.hold} onPress={() => setStep("hold")} />}
        </Card>
      )}
      <Card>
        <Heading>{m.complaints.history}</Heading>
        {row.timeline.map((entry, place) => (
          <Line
            key={entry.id}
            first={place === 0}
            title={
              <View style={entry.internal && s.inside}>
                <Strong>{complaintStep(entry)}</Strong>
                {entry.kind === "raised" && row.details && <Words>{row.details}</Words>}
                {entry.note && <Words>{entry.note}</Words>}
                <PhotoRow photos={entry.photos} urls={urls} />
              </View>
            }
            below={m.complaints.by(entry.by, formatInstant(entry.at))}
          />
        ))}
        {row.shared_with_owner && <Quiet>{m.complaints.shared}</Quiet>}
      </Card>
      {(row.may.includes("comment") || row.may.includes("note")) && <Write row={row} />}
      {!asked && may("confirm") && <Button title={m.complaints.rate} onPress={() => setStep("confirm")} />}
      {!asked && may("reopen") && <Button title={m.complaints.reopenTitle} onPress={() => setStep("reopen")} />}
      {may("share") && <Button title={m.complaints.share} onPress={() => setStep("share")} />}
      {may("withdraw") && <Button look="danger" title={m.complaints.withdraw} onPress={() => setStep("withdraw")} />}
      {step === "confirm" && <Confirm row={row} close={close} />}
      {step === "hold" && <Hold row={row} close={close} />}
      {step && step !== "confirm" && step !== "hold" && <Plain key={step} step={step} row={row} close={close} />}
    </Screen>
  );
}

/** A message to the other side, or a note that the residents do not see. */
function Write({ row }: { row: Detail }) {
  const both = row.may.includes("comment") && row.may.includes("note");
  const [text, setText] = useState("");
  const [inside, setInside] = useState(false);
  const picked = usePicked();
  const send = useChange<Detail>(
    () => async (api, path) => {
      const body = { text: text.trim(), photos: await picked.photos.upload(api, path) };
      return row.may.includes("comment") && !inside
        ? api.POST(`${S}/complaints/{complaint_id}/comments`, { params: at(path, row), body })
        : api.POST(`${S}/complaints/{complaint_id}/notes`, { params: at(path, row), body });
    },
    () => {
      setText("");
      picked.photos.clear();
    },
  );
  const errors = fieldErrors(send.error);
  return (
    <Card>
      <Failure error={send.error} />
      <Field
        label={row.may.includes("comment") ? m.complaints.write : m.complaintNote}
        value={text}
        onChangeText={setText}
        multiline
        maxLength={2000}
        error={errors.text}
      />
      {both && (
        <Line
          first
          title={m.complaints.onlyOffice}
          end={
            <Switch
              aria-label={m.complaints.onlyOffice}
              accessibilityLabel={m.complaints.onlyOffice}
              value={inside}
              onValueChange={setInside}
              trackColor={{ true: colours.good, false: "#8d847d" }}
              thumbColor="#fff"
            />
          }
        />
      )}
      <PhotoPicker picked={picked} error={errors.photos ?? errors.file} />
      <Button title={m.complaints.send} busy={send.isPending} onPress={() => send.mutate()} />
    </Card>
  );
}

function Confirm({ row, close }: { row: Detail; close: () => void }) {
  const [rating, setRating] = useState<keyof typeof m.complaints.ratings | "">("");
  const [note, setNote] = useState("");
  const send = useChange<Detail>(
    () => (api, path) =>
      api.POST(`${S}/complaints/{complaint_id}/confirm`, {
        params: at(path, row),
        body: { rating: Number(rating), note: note.trim() || null },
      }),
    close,
  );
  return (
    <Sheet title={m.complaints.yes} close={close}>
      <Failure error={send.error} />
      <Choice label={m.complaints.rate} options={m.complaints.ratings} value={rating} change={setRating} />
      <Field
        label={m.complaints.remark}
        help={m.complaints.optional}
        value={note}
        onChangeText={setNote}
        multiline
        maxLength={2000}
      />
      {rating && <Button look="main" title={m.complaints.send} busy={send.isPending} onPress={() => send.mutate()} />}
    </Sheet>
  );
}

function Hold({ row, close }: { row: Detail; close: () => void }) {
  const [reason, setReason] = useState("");
  const [until, setUntil] = useState("");
  const send = useChange<Detail>(
    () => (api, path) =>
      api.POST(`${S}/complaints/{complaint_id}/hold`, { params: at(path, row), body: { reason: reason.trim(), until } }),
    close,
  );
  const errors = fieldErrors(send.error);
  return (
    <Sheet title={m.complaints.hold} close={close}>
      <Words>{m.complaints.waitHelp}</Words>
      <Failure error={send.error} />
      <Field
        label={m.complaints.whyWait}
        value={reason}
        onChangeText={setReason}
        maxLength={500}
        error={errors.reason}
      />
      <DayField label={m.complaints.until} value={until} change={setUntil} error={errors.until} />
      <Button look="main" title={m.common.save} busy={send.isPending} onPress={() => send.mutate()} />
    </Sheet>
  );
}

const plain = (): Record<
  Exclude<Step, "confirm" | "hold">,
  { title: string; help?: string; label?: string; optional?: boolean; photos?: boolean; danger?: boolean }
> => ({
  start: { title: m.complaints.start, label: m.complaints.message, optional: true },
  resolve: { title: m.complaints.resolve, help: m.complaints.doneHelp, label: m.complaints.done, photos: true },
  reopen: { title: m.complaints.reopenTitle, label: m.complaints.stillWrong, photos: true },
  withdraw: { title: m.complaints.withdraw, help: m.complaints.withdrawHelp, danger: true },
  share: { title: m.complaints.share, help: m.complaints.shareHelp },
});

/** The steps that need at most some words and photos. */
function Plain({ step, row, close }: { step: keyof ReturnType<typeof plain>; row: Detail; close: () => void }) {
  const { title, help, label, optional, photos, danger } = plain()[step];
  const [text, setText] = useState("");
  const picked = usePicked();
  const words = text.trim();
  const send = useChange<Detail>(
    (): Call<Detail> => async (api, path) => {
      const params = at(path, row);
      const ids = photos ? await picked.photos.upload(api, path) : [];
      switch (step) {
        case "start":
          return api.POST(`${S}/complaints/{complaint_id}/start`, { params, body: { note: words || null } });
        case "resolve":
          return api.POST(`${S}/complaints/{complaint_id}/resolve`, { params, body: { note: words, photos: ids } });
        case "reopen":
          return api.POST(`${S}/complaints/{complaint_id}/reopen`, { params, body: { reason: words, photos: ids } });
        case "withdraw":
          return api.POST(`${S}/complaints/{complaint_id}/withdraw`, { params, body: {} });
        case "share":
          return api.POST(`${S}/complaints/{complaint_id}/share`, { params });
      }
    },
    close,
  );
  const errors = fieldErrors(send.error);
  return (
    <Sheet title={title} close={close}>
      {help && <Words>{help}</Words>}
      <Failure error={send.error} />
      {label && (
        <Field
          label={label}
          help={optional ? m.complaints.optional : undefined}
          value={text}
          onChangeText={setText}
          multiline
          maxLength={step === "reopen" ? 500 : 2000}
          error={errors.note ?? errors.reason}
        />
      )}
      {photos && <PhotoPicker picked={picked} error={errors.photos ?? errors.file} />}
      <Button look={danger ? "danger" : "main"} title={title} busy={send.isPending} onPress={() => send.mutate()} />
    </Sheet>
  );
}

const s = StyleSheet.create({
  marks: { flexDirection: "row", flexWrap: "wrap", gap: 8 },
  inside: { padding: 12, borderRadius: 8, backgroundColor: colours["warn-soft"] },
});
