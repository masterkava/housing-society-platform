import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { type FormEvent, useRef, useState } from "react";

import { ApiError, result, type Society, useApi } from "../app/api";
import { Button, Failure, Field, focusFirstError } from "../components/ui";
import { m } from "../i18n";

const states = Object.entries(m.states).sort(([, a], [, b]) => a.localeCompare(b));

export function RegisterSocietyPage() {
  const api = useApi();
  const queries = useQueryClient();
  const navigate = useNavigate();
  const form = useRef<HTMLFormElement>(null);
  // One key for one opened form, so that a repeated click registers one society.
  const [key] = useState(() => crypto.randomUUID());
  const register = useMutation({
    mutationFn: (values: FormData) =>
      result(
        api.POST("/platform/v1/societies", {
          params: { header: { "idempotency-key": key } },
          body: {
            name: String(values.get("name")),
            organisation_type: String(values.get("type")) as Society["organisation_type"],
            state_code: String(values.get("state")),
          },
        }),
      ),
    onSuccess: async (society) => {
      queries.setQueryData(["society", society.society_id], society);
      void queries.invalidateQueries({ queryKey: ["societies"] });
      void queries.invalidateQueries({ queryKey: ["activity"] });
      await navigate({ to: "/societies/$societyId", params: { societyId: society.society_id } });
    },
    onError: () => focusFirstError(form.current),
  });
  const errors = register.error instanceof ApiError ? register.error.fields : {};

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    register.mutate(new FormData(event.currentTarget));
  }

  return (
    <>
      <Link to="/" className="back">
        {m.common.back}
      </Link>
      <h1>{m.societies.register}</h1>
      <form ref={form} onSubmit={submit} className="panel narrow">
        {register.isError && <Failure error={register.error} />}
        <Field label={m.societies.name} help={m.societies.nameHelp} error={errors.name}>
          {(props) => <input {...props} name="name" required minLength={3} maxLength={200} autoComplete="off" />}
        </Field>
        <Field label={m.societies.type} error={errors.organisation_type}>
          {(props) => (
            <select {...props} name="type" required defaultValue="">
              <option value="" disabled>
                {m.societies.choose}
              </option>
              {Object.entries(m.type).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label={m.societies.state} error={errors.state_code}>
          {(props) => (
            <select {...props} name="state" required defaultValue="">
              <option value="" disabled>
                {m.societies.choose}
              </option>
              {states.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          )}
        </Field>
        <div className="actions">
          <Button type="submit" look="main" busy={register.isPending}>
            {register.isPending ? m.societies.saving : m.societies.save}
          </Button>
          <Link to="/" className="button plain">
            {m.common.cancel}
          </Link>
        </div>
      </form>
    </>
  );
}
