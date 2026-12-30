import type { Schemas } from "@hsp/api-client";
import { fieldErrors } from "@hsp/domain";
import { Button, Dialog, Failure } from "@hsp/ui-web";
import { useState } from "react";

import { S, useChange } from "../../app/api";
import { FormErrors, required, Text } from "../../app/form";
import { m } from "../../i18n";
import { asInput, type Audience, AudienceFields, everyone, unfinished, useCount } from "./audience";
import { Body } from "./body";

/** One step, because every second counts. The button says how many people it wakes. */
export function EmergencyDialog(props: { close: () => void; done: (sent: Schemas["NoticeView"]) => void }) {
  const [audience, setAudience] = useState<Audience>(everyone);
  // The same key for every attempt, so that a second tap never sends it twice.
  const [key] = useState(() => crypto.randomUUID());
  const count = useCount(audience);
  const confirmed = unfinished(audience) || count.isFetching ? undefined : count.data;
  const send = useChange<Schemas["NoticeView"], FormData>(
    (values) => (api, path) =>
      api.POST(`${S}/emergency-notices`, {
        params: { path, header: { "idempotency-key": key } },
        body: {
          title: required(values, "title"),
          body: required(values, "body"),
          audience: asInput(audience),
          confirmed: confirmed!,
        },
      }),
    props.done,
  );
  return (
    <Dialog title={m.notices.emergencyTitle} close={props.close} wide>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          send.mutate(new FormData(event.currentTarget), { onError: () => void count.refetch() });
        }}
      >
        <p className="notice warn">{m.notices.emergencyHelp}</p>
        {send.isError && <Failure error={send.error} />}
        <FormErrors value={fieldErrors(send.error)}>
          <Text name="title" label={m.notices.heading} required minLength={3} maxLength={120} autoFocus />
          <Body label={m.notices.emergencyBody} help={m.notices.emergencyBodyHelp} rows={3} />
          <AudienceFields value={audience} change={setAudience} />
        </FormErrors>
        <div className="actions">
          <Button type="submit" look="danger" busy={send.isPending} disabled={!confirmed?.with_login}>
            {confirmed ? m.notices.emergencySend(confirmed.with_login) : m.notices.counting}
          </Button>
          <Button onClick={props.close}>{m.common.cancel}</Button>
        </div>
      </form>
    </Dialog>
  );
}
