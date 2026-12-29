import type { Schemas } from "@hsp/api-client";
import { fieldErrors, result, STATES } from "@hsp/domain";
import { Button, Failure, Field, focusFirstError, Loading } from "@hsp/ui-web";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useRef } from "react";

import { useApi, useMay, useSocietyId } from "../app/api";
import { m } from "../i18n";
import { useProfile } from "./queries";

type Profile = Schemas["SocietyProfileView"];

export function SettingsPage() {
  const query = useProfile();
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  return (
    <>
      <h1>{m.settings.title}</h1>
      <p className="lead">{m.settings.intro}</p>
      <div className="columns">
        <Details key={query.data.details?.version ?? 0} profile={query.data} />
        <Rules profile={query.data} />
      </div>
    </>
  );
}

/** An empty entry is sent as "no value", not as an empty text. */
export const entry = (values: FormData, name: string): string | null =>
  String(values.get(name) ?? "").trim() || null;

function Details({ profile }: { profile: Profile }) {
  const api = useApi();
  const society_id = useSocietyId();
  const queries = useQueryClient();
  const form = useRef<HTMLFormElement>(null);
  const mayChange = useMay("society.profile.update");
  const details = profile.details;
  const save = useMutation({
    mutationFn: (values: FormData) =>
      result(
        api.PUT("/api/v1/societies/{society_id}/profile", {
          params: { path: { society_id } },
          body: {
            version: details?.version ?? null,
            legal_name: String(values.get("legal_name")),
            registration_number: entry(values, "registration_number"),
            address: entry(values, "address"),
            pin_code: entry(values, "pin_code"),
            pan: entry(values, "pan"),
            gstin: entry(values, "gstin"),
            financial_year_start_month: Number(values.get("month")),
          },
        }),
      ),
    onSuccess: (saved) => queries.setQueryData([society_id, "profile"], saved),
    onError: () => focusFirstError(form.current),
  });
  const errors = fieldErrors(save.error);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    save.mutate(new FormData(event.currentTarget));
  }
  const text = (name: "registration_number" | "pin_code" | "pan" | "gstin", label: string, length: number) => (
    <Field label={label} help={m.common.optional} error={errors[name]}>
      {(field) => <input {...field} name={name} maxLength={length} defaultValue={details?.[name] ?? ""} />}
    </Field>
  );
  return (
    <form ref={form} className="panel" onSubmit={submit}>
      {save.isError && <Failure error={save.error} />}
      <fieldset className="stack" disabled={!mayChange}>
        <Field label={m.settings.legalName} error={errors.legal_name}>
          {(field) => (
            <input
              {...field}
              name="legal_name"
              required
              minLength={3}
              maxLength={200}
              defaultValue={details?.legal_name ?? profile.name}
            />
          )}
        </Field>
        {text("registration_number", m.settings.registration, 200)}
        <Field label={m.settings.address} help={m.common.optional} error={errors.address}>
          {(field) => (
            <textarea {...field} name="address" rows={3} maxLength={500} defaultValue={details?.address ?? ""} />
          )}
        </Field>
        <div className="pair">
          {text("pin_code", m.settings.pin, 6)}
          <Field label={m.settings.year} error={errors.financial_year_start_month}>
            {(field) => (
              <select {...field} name="month" defaultValue={details?.financial_year_start_month ?? 4}>
                {m.months.map((month, position) => (
                  <option key={month} value={position + 1}>
                    {month}
                  </option>
                ))}
              </select>
            )}
          </Field>
        </div>
        <div className="pair">
          {text("pan", m.settings.pan, 10)}
          {text("gstin", m.settings.gstin, 15)}
        </div>
      </fieldset>
      {mayChange && (
        <Button type="submit" look="main" busy={save.isPending}>
          {m.common.save}
        </Button>
      )}
    </form>
  );
}

function Rules({ profile }: { profile: Profile }) {
  const law = profile.jurisdiction;
  return (
    <section className="panel">
      <h2>{m.settings.law}</h2>
      <p className={law.confirmed_by_lawyer ? "quiet" : "notice warn"}>
        {law.confirmed_by_lawyer ? m.settings.lawConfirmed : m.settings.lawHelp}
      </p>
      <dl className="facts">
        <dt>{m.settings.type}</dt>
        <dd>{m.organisation[profile.organisation_type]}</dd>
        <dt>{m.settings.state}</dt>
        <dd>{STATES[profile.state_code] ?? profile.state_code}</dd>
        <dt>{m.settings.classes}</dt>
        <dd>{law.member_classes.map((kind) => m.memberClass[kind]).join(", ")}</dd>
        <dt>{m.settings.certificates}</dt>
        <dd>{law.issues_share_certificates ? m.settings.yes : m.settings.no}</dd>
        <dt>{m.settings.firstVotes}</dt>
        <dd>{law.first_holder_votes ? m.settings.firstNamed : m.settings.byBylaws}</dd>
        <dt>{m.settings.dues}</dt>
        <dd>{law.transfer_needs_clear_dues ? m.settings.clearDues : m.settings.noRule}</dd>
      </dl>
    </section>
  );
}
