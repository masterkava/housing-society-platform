import type { Schemas } from "@hsp/api-client";
import { fieldErrors } from "@hsp/domain";
import { Button, Failure } from "@hsp/ui-web";
import { useState } from "react";

import { S, useChange, usePhotos } from "../../app/api";
import { Area, FormErrors, required } from "../../app/form";
import { m } from "../../i18n";
import { PhotoPicker } from "./photos";

/** A message to the resident, or a note that stays with the office. */
export function WriteForm({ row }: { row: Schemas["ComplaintView"] }) {
  // A new number empties the form.
  const [round, setRound] = useState(0);
  const photos = usePhotos();
  const send = useChange(
    (values: FormData) => async (api, path) => {
      const params = { path: { ...path, complaint_id: row.id } };
      const body = { text: required(values, "text"), photos: await photos.upload(api, path) };
      return row.may.includes("comment") && !values.get("internal")
        ? api.POST(`${S}/complaints/{complaint_id}/comments`, { params, body })
        : api.POST(`${S}/complaints/{complaint_id}/notes`, { params, body });
    },
    () => {
      setRound((now) => now + 1);
      photos.clear();
    },
  );
  const both = row.may.includes("comment") && row.may.includes("note");
  if (!row.may.includes("comment") && !row.may.includes("note")) return null;
  return (
    <form
      key={round}
      onSubmit={(event) => {
        event.preventDefault();
        send.mutate(new FormData(event.currentTarget));
      }}
    >
      {send.isError && <Failure error={send.error} />}
      <FormErrors value={fieldErrors(send.error)}>
        <Area name="text" label={row.may.includes("comment") ? m.complaints.write : m.complaintNote} required />
        {both && (
          <label className="tick">
            <input type="checkbox" name="internal" />
            {m.complaints.onlyOffice}
          </label>
        )}
        <PhotoPicker photos={photos} />
      </FormErrors>
      <Button type="submit" busy={send.isPending}>
        {m.complaints.send}
      </Button>
    </form>
  );
}
