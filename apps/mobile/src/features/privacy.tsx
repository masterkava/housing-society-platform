import { formatDay } from "@hsp/domain";
import { S, useChange, useRead, useSocietyId } from "@hsp/society-client";
import { useRouter } from "expo-router";

import { Button, Card, Failure, Heading, Line, LinkLine, Loading, Quiet, Screen, Title, Words } from "../components/ui";
import { m } from "../i18n";
import { Back } from "./back";

const useNotice = () =>
  useRead(["privacy-notice"], (api, path) => api.GET(`${S}/privacy-notice`, { params: { path } }));

function useOpen() {
  const router = useRouter();
  const societyId = useSocietyId();
  return () => router.navigate({ pathname: "/s/[societyId]/privacy", params: { societyId } });
}

/** On the first screen, until somebody has read it. */
export function PrivacyNews() {
  const open = useOpen();
  const notice = useNotice().data;
  if (!notice || notice.seen_at) return null;
  return (
    <Card>
      <Heading>{m.privacy.title}</Heading>
      <Words>{m.privacy.news}</Words>
      <Button title={m.privacy.read} onPress={open} />
    </Card>
  );
}

/** Always there, under one's own page. */
export function PrivacyLink() {
  return (
    <Card>
      <LinkLine
        first
        label={m.privacy.title}
        title={m.privacy.title}
        below={m.privacy.lead}
        end={<Quiet>›</Quiet>}
        onPress={useOpen()}
      />
    </Card>
  );
}

export function Privacy() {
  const query = useNotice();
  const notice = query.data;
  // Whatever the server said about the version, the next look shows what is true now.
  const seen = useChange<unknown>(() => (api, path) =>
    api.POST(`${S}/privacy-notice/seen`, { params: { path }, body: { version: notice!.version } }),
  );
  return (
    <Screen>
      <Back to="me" />
      <Title>{m.privacy.title}</Title>
      {query.isPending && <Loading />}
      <Failure error={query.error} retry={() => void query.refetch()} />
      {notice && (
        <>
          {m.privacy.parts.map(({ title, lines }) => (
            <Card key={title}>
              <Heading>{title}</Heading>
              {lines.map((line) => (
                <Words key={line}>{line}</Words>
              ))}
            </Card>
          ))}
          <Card>
            <Heading>{m.privacy.howLong}</Heading>
            <Words>{m.privacy.byLaw}</Words>
            {notice.deleted_after.length === 0 ? (
              <Words>{m.privacy.notYet}</Words>
            ) : (
              <>
                <Words>{m.privacy.goes}</Words>
                {notice.deleted_after.map(({ kind, days }) => (
                  <Line key={kind} title={m.oldKind[kind]} below={m.privacy.after(days)} />
                ))}
              </>
            )}
          </Card>
          <Card>
            <Heading>{m.privacy.rights}</Heading>
            <Words>{m.privacy.ask}</Words>
            <Words>{m.privacy.board}</Words>
          </Card>
          <Failure error={seen.error} />
          {notice.seen_at ? (
            <Quiet>{m.privacy.wasRead(formatDay(notice.seen_at))}</Quiet>
          ) : (
            <>
              <Button title={m.privacy.done} look="main" busy={seen.isPending} onPress={() => seen.mutate()} />
              <Quiet>{m.privacy.noConsent}</Quiet>
            </>
          )}
        </>
      )}
    </Screen>
  );
}
