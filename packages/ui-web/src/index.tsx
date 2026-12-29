import { ApiError } from "@hsp/domain";
import { type ComponentProps, createContext, type ReactNode, use, useEffect, useId, useRef } from "react";

export { Buildings } from "./buildings";

/** The texts that the shared parts need. Each app gives them once, in its own language. */
export interface Wording {
  loading: string;
  retry: string;
  reference: string;
  /** By the server's error code. `unknown` serves for the rest. */
  errors: Record<string, string>;
  /** By the server's code for a field. `other` serves for the rest. */
  fields: Record<string, string>;
}

const Words = createContext<Wording | null>(null);

export function UiWording({ words, children }: { words: Wording; children: ReactNode }) {
  return <Words value={words}>{children}</Words>;
}

function useWords(): Wording {
  const words = use(Words);
  if (!words) throw new Error("UiWording is missing");
  return words;
}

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

/** `tone` is one of the colours in styles.css. */
export function Badge({ tone, children }: { tone: "blue" | "good" | "warn" | "bad" | "plain"; children: ReactNode }) {
  return <span className={`badge ${tone}`}>{children}</span>;
}

export function Loading() {
  const words = useWords();
  return (
    <p className="loading" role="status">
      {words.loading}
    </p>
  );
}

export function Failure({ error, retry }: { error: Error; retry?: () => void }) {
  const words = useWords();
  const known = error instanceof ApiError ? error : new ApiError();
  return (
    <div className="notice bad" role="alert">
      <p>{words.errors[known.code] ?? words.errors.unknown}</p>
      {known.requestId && known.code !== "request.invalid" && (
        <p className="quiet">
          {words.reference}: <code>{known.requestId}</code>
        </p>
      )}
      {retry && <Button onClick={retry}>{words.retry}</Button>}
    </div>
  );
}

interface FieldProps {
  label: string;
  help?: string;
  /** The server's code for what is wrong with it. */
  error?: string | undefined;
  children: (props: {
    id: string;
    "aria-describedby": string | undefined;
    "aria-invalid": boolean;
  }) => ReactNode;
}

export function Field({ label, help, error, children }: FieldProps) {
  const id = useId();
  const words = useWords();
  const described = [error && `${id}-error`, help && `${id}-help`].filter(Boolean).join(" ");
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {children({ id, "aria-describedby": described || undefined, "aria-invalid": Boolean(error) })}
      {error && (
        <p id={`${id}-error`} className="field-error">
          {words.fields[error] ?? words.fields.other}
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
export function Dialog(props: { title: string; close: () => void; wide?: boolean; children: ReactNode }) {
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
      className={props.wide ? "wide" : ""}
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
