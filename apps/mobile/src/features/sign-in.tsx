import { fieldErrors, result } from "@hsp/domain";
import type { SocietyApi } from "@hsp/api-client";
import type { SessionState, SocietySession } from "@hsp/society-client";
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { House } from "../components/house";
import { Button, Failure, Field, Notice, Screen, Title, Words } from "../components/ui";
import { m } from "../i18n";
import { LanguageChoice } from "./preferences";

export function SignIn(props: { api: SocietyApi; session: SocietySession; state: SessionState }) {
  const { api, session } = props;
  const [contact, setContact] = useState("");
  const [code, setCode] = useState("");
  const send = useMutation({
    mutationFn: () => {
      const value = contact.trim();
      return result(api.POST("/api/v1/auth/codes", { body: { kind: value.includes("@") ? "email" : "phone", value } }));
    },
  });
  const enter = useMutation({
    mutationFn: () =>
      result(
        api.POST("/api/v1/auth/code-sign-ins", {
          body: { challenge_id: send.data!.challenge_id, code, client: "mobile" },
        }),
      ),
    onSuccess: (tokens) => session.accept(tokens),
  });
  return (
    <Screen>
      <House floor="3">{null}</House>
      <LanguageChoice />
      <Title>{m.signIn.title}</Title>
      {props.state === "expired" && !send.data && <Notice tone="warn">{m.signIn.expired}</Notice>}
      {send.data ? (
        <>
          <Words>{m.signIn.sent(contact.trim())}</Words>
          <Failure error={enter.error} />
          <Field
            key="code"
            label={m.signIn.code}
            value={code}
            onChangeText={setCode}
            inputMode="numeric"
            maxLength={6}
            autoComplete="one-time-code"
            textContentType="oneTimeCode"
            autoFocus
            error={fieldErrors(enter.error).code}
            onSubmitEditing={() => enter.mutate()}
          />
          <Button title={m.signIn.enter} look="main" busy={enter.isPending} onPress={() => enter.mutate()} />
          <Button
            title={m.signIn.other}
            onPress={() => {
              send.reset();
              enter.reset();
              setCode("");
            }}
          />
        </>
      ) : (
        <>
          <Failure error={send.error} />
          <Field
            key="contact"
            label={m.signIn.contact}
            help={m.signIn.help}
            value={contact}
            onChangeText={setContact}
            autoCapitalize="none"
            autoCorrect={false}
            keyboardType="email-address"
            autoComplete="tel"
            error={fieldErrors(send.error).value}
            onSubmitEditing={() => send.mutate()}
          />
          <Button title={m.signIn.send} look="main" busy={send.isPending} onPress={() => send.mutate()} />
        </>
      )}
    </Screen>
  );
}
