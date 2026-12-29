import type { SocietyApi } from "@hsp/api-client";
import { fieldErrors, result } from "@hsp/domain";
import { Buildings, Button, Failure, Field } from "@hsp/ui-web";
import { useMutation } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";

import { m } from "../i18n";
import type { SessionState, SocietySession } from "./api";

type Sent = { challengeId: string; to: string };

export function SignInPage(props: { api: SocietyApi; session: SocietySession; state: SessionState }) {
  const [sent, setSent] = useState<Sent | null>(null);
  return (
    <main className="sign-in">
      <div>
        <p className="brand">
          <img src="/icon.svg" alt="" width="36" height="36" />
          {m.product}
        </p>
        <h1>{m.signIn.title}</h1>
        <p className="lead">{m.signIn.intro}</p>
        {props.state === "expired" && !sent && (
          <p className="notice warn" role="status">
            {m.signIn.expired}
          </p>
        )}
        {sent ? (
          <CodeForm api={props.api} session={props.session} sent={sent} back={() => setSent(null)} />
        ) : (
          <ContactForm api={props.api} done={setSent} />
        )}
      </div>
      <Buildings />
    </main>
  );
}

function ContactForm({ api, done }: { api: SocietyApi; done: (sent: Sent) => void }) {
  const send = useMutation({
    mutationFn: async (value: string) => {
      const kind = value.includes("@") ? "email" : "phone";
      const { challenge_id } = await result(api.POST("/api/v1/auth/codes", { body: { kind, value } }));
      return { challengeId: challenge_id, to: value };
    },
    onSuccess: done,
  });
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    send.mutate(String(new FormData(event.currentTarget).get("contact")).trim());
  }
  return (
    <form onSubmit={submit}>
      {send.isError && <Failure error={send.error} />}
      <Field label={m.signIn.contact} help={m.signIn.contactHelp} error={fieldErrors(send.error).value}>
        {(field) => <input {...field} name="contact" required maxLength={254} autoComplete="username" autoFocus />}
      </Field>
      <Button type="submit" look="main" busy={send.isPending}>
        {m.signIn.send}
      </Button>
    </form>
  );
}

function CodeForm(props: { api: SocietyApi; session: SocietySession; sent: Sent; back: () => void }) {
  const { api, session, sent, back } = props;
  const enter = useMutation({
    mutationFn: (code: string) =>
      result(
        api.POST("/api/v1/auth/code-sign-ins", {
          body: { challenge_id: sent.challengeId, code, client: "web" },
        }),
      ),
    onSuccess: (tokens) => session.accept(tokens),
  });
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    enter.mutate(String(new FormData(event.currentTarget).get("code")));
  }
  return (
    <form onSubmit={submit}>
      <p role="status">{m.signIn.codeSent(sent.to)}</p>
      {enter.isError && <Failure error={enter.error} />}
      <Field label={m.signIn.code} error={fieldErrors(enter.error).code}>
        {(field) => (
          <input
            {...field}
            name="code"
            className="code"
            required
            pattern="[0-9]{6}"
            maxLength={6}
            inputMode="numeric"
            autoComplete="one-time-code"
            autoFocus
          />
        )}
      </Field>
      <div className="actions">
        <Button type="submit" look="main" busy={enter.isPending}>
          {m.signIn.enter}
        </Button>
        <Button onClick={back}>{m.signIn.other}</Button>
      </div>
    </form>
  );
}
