import { type ComponentProps, type ReactNode, useEffect, useId, useRef } from "react";

import { ApiError, type Society } from "../app/api";
import { m } from "../i18n";

export function Button({
  look = "plain",
  busy = false,
  children,
  ...rest
}: ComponentProps<"button"> & { look?: "main" | "plain" | "danger"; busy?: boolean }) {
  return (
    <button type="button" {...rest} className={`button ${look}`} disabled={busy || rest.disabled} aria-busy={busy}>
      {children}
    </button>
  );
}

export function StatusBadge({ status }: { status: Society["status"] }) {
  return <span className={`badge ${status}`}>{m.status[status]}</span>;
}

export function Loading() {
  return (
    <p className="loading" role="status">
      {m.common.loading}
    </p>
  );
}

export function Failure({ error, retry }: { error: Error; retry?: () => void }) {
  const known = error instanceof ApiError ? error : new ApiError();
  return (
    <div className="notice bad" role="alert">
      <p>{known.message}</p>
      {known.requestId && (
        <p className="quiet">
          {m.common.reference}: <code>{known.requestId}</code>
        </p>
      )}
      {retry && <Button onClick={retry}>{m.common.retry}</Button>}
    </div>
  );
}

interface FieldProps {
  label: string;
  help?: string;
  error?: string | undefined;
  children: (props: {
    id: string;
    "aria-describedby": string | undefined;
    "aria-invalid": boolean;
  }) => ReactNode;
}

export function Field({ label, help, error, children }: FieldProps) {
  const id = useId();
  const described = [error && `${id}-error`, help && `${id}-help`].filter(Boolean).join(" ");
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {children({ id, "aria-describedby": described || undefined, "aria-invalid": Boolean(error) })}
      {error && (
        <p id={`${id}-error`} className="field-error">
          {error}
        </p>
      )}
      {help && (
        <p id={`${id}-help`} className="quiet">
          {help}
        </p>
      )}
    </div>
  );
}

/** The browser's own dialog keeps the focus inside and closes with Escape. */
export function Dialog(props: { title: string; close: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-labelledby={id}
      onCancel={(event) => {
        event.preventDefault();
        props.close();
      }}
    >
      <h2 id={id}>{props.title}</h2>
      {props.children}
    </dialog>
  );
}

/** Puts the cursor on the first field that the server refused. */
export function focusFirstError(form: HTMLFormElement | null) {
  requestAnimationFrame(() =>
    form?.querySelector<HTMLElement>("[aria-invalid=true]")?.focus(),
  );
}
