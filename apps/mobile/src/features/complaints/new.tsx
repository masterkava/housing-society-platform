import type { Schemas } from "@hsp/api-client";
import { fieldErrors } from "@hsp/domain";
import { S, useChange, useSocietyId } from "@hsp/society-client";
import { useRouter } from "expo-router";
import { useState } from "react";

import { Button, Card, Choice, Failure, Field, Loading, Quiet, Screen, Title, Words } from "../../components/ui";
import { m } from "../../i18n";
import { Back } from "../back";
import { useHomes } from "../homes";
import { useComplaintHomes } from "./list";
import { PhotoPicker, usePicked } from "./photos";

type Detail = Schemas["ComplaintView"];

export function NewComplaint() {
  const router = useRouter();
  const societyId = useSocietyId();
  const query = useHomes();
  const homes = useComplaintHomes();
  const [chosen, setChosen] = useState("");
  const [category, setCategory] = useState<Detail["category"] | "">("");
  const [place, setPlace] = useState<Detail["place"]>("home");
  const [priority, setPriority] = useState<Detail["priority"]>("normal");
  const [title, setTitle] = useState("");
  const [details, setDetails] = useState("");
  const [location, setLocation] = useState("");
  const [missing, setMissing] = useState(false);
  // The server does it once, however often this is sent.
  const [key] = useState(() => `app-${Date.now()}-${Math.random().toString(36).slice(2)}`);
  const picked = usePicked();
  const home = homes.find((one) => one.unit_id === chosen) ?? homes[0];
  const send = useChange<Detail>(
    () => async (api, path) =>
      api.POST(`${S}/my-complaints`, {
        params: { path, header: { "idempotency-key": key } },
        body: {
          unit_id: home?.unit_id ?? "",
          title: title.trim(),
          details: details.trim() || null,
          category: category || "other",
          priority,
          place,
          location: location.trim() || null,
          photos: await picked.photos.upload(api, path),
        },
      }),
    (saved) =>
      router.replace({
        pathname: "/s/[societyId]/complaints/[complaintId]",
        params: { societyId, complaintId: saved.id },
      }),
  );
  const errors = fieldErrors(send.error);
  return (
    <Screen>
      <Back to="complaints" />
      <Title>{m.complaints.newTitle}</Title>
      {query.isPending && <Loading />}
      <Failure error={query.error} retry={() => void query.refetch()} />
      {query.data && !home && (
        <Card>
          <Words>{m.home.none}</Words>
        </Card>
      )}
      {home && (
        <>
          <Card>
            {homes.length > 1 && (
              <Choice
                label={m.complaints.flat}
                options={Object.fromEntries(homes.map((one) => [one.unit_id, one.unit_label]))}
                value={home.unit_id}
                change={setChosen}
              />
            )}
            <Choice
              label={m.complaints.kind}
              options={m.complaintCategory}
              value={category}
              change={setCategory}
              error={missing && !category ? "uuid_type" : undefined}
            />
            <Field
              label={m.complaints.what}
              help={m.complaints.whatHelp}
              value={title}
              onChangeText={setTitle}
              maxLength={120}
              error={errors.title}
            />
            <Choice
              label={m.complaints.where}
              options={m.complaintPlace}
              value={place}
              change={setPlace}
              error={errors.place}
            />
            <Field
              label={m.complaints.spot}
              help={m.complaints.spotHelp}
              value={location}
              onChangeText={setLocation}
              error={errors.location}
            />
            <Field
              label={m.complaints.details}
              help={m.complaints.detailsHelp}
              value={details}
              onChangeText={setDetails}
              multiline
              maxLength={2000}
              error={errors.details}
            />
            <Choice
              label={m.complaints.urgency}
              options={m.complaintPriority}
              value={priority}
              change={setPriority}
            />
            <Quiet>{m.complaints.urgentHelp}</Quiet>
            <PhotoPicker picked={picked} error={errors.photos ?? errors.file} />
          </Card>
          <Failure error={send.error} />
          <Button
            title={m.complaints.send}
            look="main"
            busy={send.isPending}
            onPress={() => {
              setMissing(true);
              if (category) send.mutate();
            }}
          />
        </>
      )}
    </Screen>
  );
}
