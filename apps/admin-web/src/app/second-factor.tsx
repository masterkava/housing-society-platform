import { fieldErrors, result } from "@hsp/domain";
import { Button, Dialog, Failure, Field, Loading } from "@hsp/ui-web";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { encode } from "uqr";

import { m } from "../i18n";
import { useApi, useSession } from "./api";
import { useFactorWanted } from "./session";

/** Opens when the server wants a second factor. The request that needed it then runs again. */
export function SecondFactor() {
  const session = useSession();
  return useFactorWanted(session) ? <Ask /> : null;
}

function Ask() {
  const api = useApi();
  const session = useSession();
  const account = useQuery({ queryKey: ["account"], queryFn: () => result(api.GET("/api/v1/me")) });
  return (
    <Dialog title={m.factor.title} close={() => session.answerFactor(false)}>
      {account.isPending && <Loading />}
      {account.isError && <Failure error={account.error} />}
      {account.data && (account.data.has_authenticator ? <Confirm /> : <SetUp />)}
    </Dialog>
  );
}

function Code(props: { busy: boolean; error: Error | null; submit: (code: string) => void }) {
  const session = useSession();
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        props.submit(String(new FormData(event.currentTarget).get("code")).replace(/\s/g, ""));
      }}
    >
      {props.error && <Failure error={props.error} />}
      <Field label={m.factor.code} error={fieldErrors(props.error).code}>
        {(field) => (
          <input {...field} name="code" className="code" required autoFocus autoComplete="one-time-code" maxLength={20} />
        )}
      </Field>
      <div className="actions">
        <Button type="submit" look="main" busy={props.busy}>
          {m.factor.confirm}
        </Button>
        <Button onClick={() => session.answerFactor(false)}>{m.common.cancel}</Button>
      </div>
    </form>
  );
}

function Confirm() {
  const api = useApi();
  const session = useSession();
  const send = useMutation({
    mutationFn: (code: string) => result(api.POST("/api/v1/me/step-ups", { body: { code } })),
    onSuccess: () => session.answerFactor(true),
  });
  return (
    <>
      <p>{m.factor.help}</p>
      <Code busy={send.isPending} error={send.error} submit={send.mutate} />
    </>
  );
}

function SetUp() {
  const api = useApi();
  const session = useSession();
  const [codes, setCodes] = useState<string[]>([]);
  const start = useQuery({
    queryKey: ["new-authenticator"],
    queryFn: () => result(api.POST("/api/v1/me/authenticator")),
    staleTime: Infinity,
    gcTime: 0,
  });
  const send = useMutation({
    mutationFn: (code: string) => result(api.POST("/api/v1/me/authenticator/confirm", { body: { code } })),
    onSuccess: (answer) => setCodes(answer.recovery_codes),
  });
  if (codes.length > 0)
    return (
      <>
        <p>{m.factor.recovery}</p>
        <ul className="recovery">
          {codes.map((code) => (
            <li key={code}>
              <code>{code}</code>
            </li>
          ))}
        </ul>
        <Button look="main" onClick={() => session.answerFactor(true)}>
          {m.factor.kept}
        </Button>
      </>
    );
  if (start.isPending) return <Loading />;
  if (start.isError) return <Failure error={start.error} />;
  return (
    <>
      <p>{m.factor.setUp}</p>
      <div className="authenticator">
        <QrCode text={start.data.uri} />
        <p className="quiet">
          {m.factor.byHand} <code>{start.data.secret}</code>
        </p>
      </div>
      <Code busy={send.isPending} error={send.error} submit={send.mutate} />
    </>
  );
}

function QrCode({ text }: { text: string }) {
  const { data, size } = encode(text, { border: 2 });
  const squares = data.flatMap((row, y) => row.flatMap((on, x) => (on ? [`M${x} ${y}h1v1h-1z`] : [])));
  return (
    <svg viewBox={`0 0 ${size} ${size}`} role="img" aria-label={m.factor.picture}>
      <path d={`M0 0h${size}v${size}H0z`} fill="#fff" />
      <path d={squares.join("")} fill="#000" />
    </svg>
  );
}
