import { formatDay, result } from "@hsp/domain";
import { Badge, Button, Failure, Loading } from "@hsp/ui-web";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { useApi, useMySocieties } from "../app/api";
import { m } from "../i18n";

const TONES = { onboarding: "blue", active: "good", suspended: "warn", closed: "plain" } as const;

export function SocietiesPage() {
  const query = useMySocieties();
  const societies = query.data?.items ?? [];
  return (
    <main id="content" tabIndex={-1} className="narrow-page">
      <h1>{m.societies.title}</h1>
      <Invitations />
      {query.isPending && <Loading />}
      {query.isError && <Failure error={query.error} retry={() => void query.refetch()} />}
      {query.isSuccess && societies.length === 0 && (
        <div className="empty">
          <h2>{m.societies.empty}</h2>
          <p>{m.societies.emptyHelp}</p>
        </div>
      )}
      {societies.length > 0 && (
        <>
          <p className="lead">{m.societies.choose}</p>
          <ul className="choices">
            {societies.map((society) => (
              <li key={society.society_id}>
                <Link to="/s/$societyId" params={{ societyId: society.society_id }}>
                  <strong>{society.name}</strong>
                  <Badge tone={TONES[society.status]}>{m.status[society.status]}</Badge>
                </Link>
              </li>
            ))}
          </ul>
        </>
      )}
    </main>
  );
}

function Invitations() {
  const api = useApi();
  const queries = useQueryClient();
  const query = useQuery({
    queryKey: ["my-invitations"],
    queryFn: () => result(api.GET("/api/v1/me/invitations")),
  });
  const answer = useMutation({
    mutationFn: async ({ id, accept }: { id: string; accept: boolean }): Promise<void> => {
      const request = { params: { path: { invitation_id: id } } };
      if (accept) await result(api.POST("/api/v1/me/invitations/{invitation_id}/accept", request));
      else await result(api.POST("/api/v1/me/invitations/{invitation_id}/decline", request));
    },
    onSettled: () => {
      void queries.invalidateQueries({ queryKey: ["my-invitations"] });
      void queries.invalidateQueries({ queryKey: ["my-societies"] });
    },
  });
  return (
    <>
      {answer.isError && <Failure error={answer.error} />}
      {query.data?.items.map((invitation) => (
        <section key={invitation.id} className="panel">
          <h2>{m.societies.invited(invitation.society_name)}</h2>
          <p>{m.societies.until(formatDay(invitation.expires_at))}</p>
          <div className="actions">
            <Button
              look="main"
              busy={answer.isPending}
              onClick={() => answer.mutate({ id: invitation.id, accept: true })}
            >
              {m.societies.accept}
            </Button>
            <Button busy={answer.isPending} onClick={() => answer.mutate({ id: invitation.id, accept: false })}>
              {m.societies.decline}
            </Button>
          </div>
        </section>
      ))}
    </>
  );
}
