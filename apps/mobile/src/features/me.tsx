import { colours } from "@hsp/design-tokens";
import type { Schemas } from "@hsp/api-client";
import { S, useChange, useRead, useSession, useSocietyId } from "@hsp/society-client";
import { Switch } from "react-native";

import { Button, Card, Failure, Heading, Line, Loading, Quiet, Screen, Title, Words } from "../components/ui";
import { m } from "../i18n";
import { AlertChoices } from "./alerts";
import { Back } from "./back";
import { Preferences } from "./preferences";
import { PrivacyLink } from "./privacy";
import { SocietyName } from "./societies";

type Contact = Schemas["ContactView"];

export function Me() {
  const societyId = useSocietyId();
  const session = useSession();
  const query = useRead(["my-record"], (api, path) => api.GET(`${S}/my-record`, { params: { path } }));
  const share = useChange<unknown, Contact>((contact) => (api, path) =>
    api.PUT(`${S}/my-contact-points/{contact_id}`, {
      params: { path: { ...path, contact_id: contact.id } },
      body: { visibility: contact.visibility === "committee" ? "private" : "committee" },
    }),
  );
  const mine = query.data;
  return (
    <Screen>
      <Back to="society" />
      <SocietyName societyId={societyId} />
      <Title>{mine?.party?.display_name ?? m.me.title}</Title>
      <Preferences />
      {query.isPending && <Loading />}
      <Failure error={query.error} retry={() => void query.refetch()} />
      {mine && !mine.party && (
        <Card>
          <Words>{m.me.noRecord}</Words>
        </Card>
      )}
      {mine?.party && (
        <Card>
          <Heading>{m.me.contacts}</Heading>
          <Quiet>{m.me.contactsHelp}</Quiet>
          <Failure error={share.error} />
          {mine.contacts.map((contact, place) => {
            const shown = contact.value ?? contact.hint;
            return (
              <Line
                key={contact.id}
                first={place === 0}
                title={shown}
                below={contact.visibility === "committee" ? m.me.shared : m.me.private}
                end={
                  <Switch
                    aria-label={m.me.share(shown)}
                    accessibilityLabel={m.me.share(shown)}
                    value={contact.visibility === "committee"}
                    disabled={share.isPending}
                    onValueChange={() => share.mutate(contact)}
                    trackColor={{ true: colours.good, false: "#8d847d" }}
                    thumbColor="#fff"
                  />
                }
              />
            );
          })}
        </Card>
      )}
      <AlertChoices />
      <PrivacyLink />
      <Button title={m.signIn.out} onPress={() => void session.signOut()} />
    </Screen>
  );
}
