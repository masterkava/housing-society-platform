import { colours, touch } from "@hsp/design-tokens";
import { result } from "@hsp/domain";
import { useApi, useMySocieties, useSession, useSocietyId } from "@hsp/society-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import { Pressable, StyleSheet, View } from "react-native";

import { TabIcon } from "../components/tab-icon";
import { Button, Card, Failure, Loading, Quiet, Screen, Strong, Title, Words } from "../components/ui";
import { m } from "../i18n";

/** Which society. Whoever has only one goes straight in, unless they came here to choose. */
export function Societies({ open }: { open: (societyId: string) => void }) {
  const api = useApi();
  const session = useSession();
  const queries = useQueryClient();
  const societies = useMySocieties();
  const invitations = useQuery({
    queryKey: ["my-invitations"],
    queryFn: () => result(api.GET("/api/v1/me/invitations")),
  });
  const answer = useMutation({
    mutationFn: async ({ id, accept }: { id: string; accept: boolean }) => {
      const request = { params: { path: { invitation_id: id } } };
      if (accept) await result(api.POST("/api/v1/me/invitations/{invitation_id}/accept", request));
      else await result(api.POST("/api/v1/me/invitations/{invitation_id}/decline", request));
    },
    onSuccess: () => queries.invalidateQueries(),
  });
  if (societies.isPending || invitations.isPending) return <Loading />;
  return (
    <Screen>
      <Title>{m.societies.title}</Title>
      <Failure error={societies.error ?? invitations.error} retry={() => void queries.refetchQueries()} />
      <Failure error={answer.error} />
      {invitations.data?.items.map((one) => (
        <Card key={one.id}>
          <Strong>{m.societies.invited(one.society_name)}</Strong>
          <Button
            title={m.societies.accept}
            look="main"
            busy={answer.isPending}
            onPress={() => answer.mutate({ id: one.id, accept: true })}
          />
          <Button title={m.societies.decline} onPress={() => answer.mutate({ id: one.id, accept: false })} />
        </Card>
      ))}
      {societies.data?.items.map((one) => (
        <Pressable
          key={one.society_id}
          role="link"
          aria-label={one.name}
          onPress={() => open(one.society_id)}
          style={({ pressed }) => pressed && s.pressed}
        >
          <Card>
            <Strong>{one.name}</Strong>
          </Card>
        </Pressable>
      ))}
      {societies.data?.items.length === 0 && invitations.data?.items.length === 0 && (
        <Card>
          <Strong>{m.societies.empty}</Strong>
          <Words>{m.societies.emptyHelp}</Words>
        </Card>
      )}
      <Button title={m.signIn.out} onPress={() => void session.signOut()} />
    </Screen>
  );
}

/** On top of each tab: which society it is, and the way to what is about oneself. */
export function Top() {
  const router = useRouter();
  const societyId = useSocietyId();
  return (
    <View style={s.top}>
      <View style={s.grow}>
        <SocietyName societyId={societyId} />
      </View>
      <Pressable
        role="link"
        aria-label={m.me.open}
        onPress={() => router.navigate({ pathname: "/s/[societyId]/me", params: { societyId } })}
        style={({ pressed }) => [s.me, pressed && s.pressed]}
      >
        <TabIcon name="me" color={colours.ink} />
      </Pressable>
    </View>
  );
}

/** The name of the society on top of every page, and the way to another one. */
export function SocietyName({ societyId }: { societyId: string }) {
  const router = useRouter();
  const societies = useMySocieties().data?.items ?? [];
  const name = societies.find((one) => one.society_id === societyId)?.name;
  if (!name) return null;
  return (
    <Pressable
      role="link"
      aria-label={`${name}. ${m.societies.switch}`}
      onPress={() => router.navigate({ pathname: "/", params: { choose: "1" } })}
      style={s.name}
    >
      <Quiet>
        {name} {societies.length > 1 ? "▾" : ""}
      </Quiet>
    </Pressable>
  );
}

const s = StyleSheet.create({
  pressed: { opacity: 0.6 },
  top: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 12 },
  grow: { flex: 1 },
  me: {
    width: touch,
    height: touch,
    alignItems: "center",
    justifyContent: "center",
    borderRadius: touch / 2,
    backgroundColor: colours.panel,
  },
  name: { minHeight: 32, justifyContent: "center", alignSelf: "flex-start" },
});
