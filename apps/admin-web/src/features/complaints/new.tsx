import type { Schemas } from "@hsp/api-client";
import { useState } from "react";

import { S, usePhotos } from "../../app/api";
import { Area, entry, FormDialog, Pick, required, Text } from "../../app/form";
import { m } from "../../i18n";
import { useOnce } from "../billing/shared";
import { asTree, placeOf, useNodes } from "../queries";
import { type Flat, UnitPicker } from "../unit-picker";
import { PhotoPicker } from "./photos";

type Detail = Schemas["ComplaintView"];

/** For somebody who called or came by, or for what the office saw itself. */
export function NewComplaintDialog(props: { close: () => void; done: (saved: Detail) => void }) {
  const key = useOnce();
  const photos = usePhotos();
  const nodes = useNodes().data ?? [];
  const [place, setPlace] = useState<Detail["place"]>("home");
  const [flat, setFlat] = useState<Flat | null>(null);
  const [reported, setReported] = useState(false);
  const aboutFlat = place === "home" || reported;
  const buildings = Object.fromEntries(asTree(nodes).map(({ node }) => [node.id, placeOf(nodes, node.id)]));
  return (
    <FormDialog<Detail>
      title={m.complaints.add}
      wide
      close={props.close}
      done={props.done}
      send={(values) => async (api, path) =>
        api.POST(`${S}/complaints`, {
          params: { path, header: { "idempotency-key": key } },
          body: {
            title: required(values, "title"),
            details: entry(values, "details"),
            category: required(values, "category") as Detail["category"],
            priority: required(values, "priority") as Detail["priority"],
            place,
            location: entry(values, "location"),
            unit_id: aboutFlat ? (flat?.id ?? null) : null,
            node_id: place === "building" && !aboutFlat ? entry(values, "node_id") : null,
            photos: await photos.upload(api, path),
          },
        })
      }
    >
      <Text name="title" label={m.complaints.what} required minLength={3} maxLength={120} autoFocus />
      <Area name="details" label={m.complaints.details} help={m.common.optional} />
      <div className="pair roomy">
        <Pick name="category" label={m.complaints.kind} options={m.complaintCategory} />
        <Pick name="priority" label={m.complaints.urgency} options={m.complaintPriority} />
        <Pick
          name="place"
          label={m.complaints.place}
          options={m.complaintPlace}
          value={place}
          onChange={(event) => setPlace(event.target.value as Detail["place"])}
        />
        <Text name="location" label={m.complaints.spot} help={m.complaints.spotHelp} />
      </div>
      {place !== "home" && (
        <label className="tick">
          <input type="checkbox" checked={reported} onChange={(event) => setReported(event.target.checked)} />
          {m.complaints.ofFlat}
        </label>
      )}
      {place === "building" && !reported && (
        <Pick
          name="node_id"
          label={m.complaints.building}
          options={{ "": m.complaints.chooseBuilding, ...buildings }}
          required
        />
      )}
      {aboutFlat && (
        <>
          <UnitPicker name="unit_id" value={flat} choose={setFlat} />
          <p className="quiet">{m.complaints.ofFlatHelp}</p>
        </>
      )}
      <PhotoPicker photos={photos} />
    </FormDialog>
  );
}
