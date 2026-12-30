import { fieldErrors } from "@hsp/domain";
import { Button, Failure } from "@hsp/ui-web";
import { useMutation } from "@tanstack/react-query";

import { TAKEN_FILES, uploadFile, useApi, useSocietyId } from "../app/api";
import { m, words } from "../i18n";

export interface PickedFile {
  id: string;
  name: string;
}

/** Sends the file at once, so that saving the form stays quick. It is attached on saving. */
export function FilePicker(props: {
  words: { file: string; fileHelp: string; sending: string };
  file: PickedFile | null;
  change: (file: PickedFile | null) => void;
}) {
  const api = useApi();
  const path = { society_id: useSocietyId() };
  const send = useMutation({
    mutationFn: async (file: File) => ({ id: await uploadFile(api, path, file), name: file.name }),
    onSuccess: props.change,
  });
  if (props.file)
    return (
      <div className="field picked">
        <span className="quiet">{props.words.file}</span>
        <strong>{props.file.name}</strong>
        <Button onClick={() => props.change(null)}>{m.common.remove}</Button>
      </div>
    );
  const wrong = fieldErrors(send.error).file;
  return (
    <>
      <label className="file">
        <input
          type="file"
          accept={TAKEN_FILES}
          disabled={send.isPending}
          onChange={(event) => {
            const file = event.target.files?.[0];
            if (file) send.mutate(file);
          }}
        />
        {send.isPending ? props.words.sending : props.words.file}
        <span className="quiet under">{props.words.fileHelp}</span>
      </label>
      {wrong ? <p className="field-error">{words.fields[wrong] ?? words.fields.other}</p> : send.isError && <Failure error={send.error} />}
    </>
  );
}
