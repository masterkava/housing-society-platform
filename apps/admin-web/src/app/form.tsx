import { fieldErrors } from "@hsp/domain";
import { Button, Dialog, Failure, Field } from "@hsp/ui-web";
import { type ComponentProps, createContext, type ReactNode, use } from "react";

import { m } from "../i18n";
import { type Call, useChange } from "./api";

export const FormErrors = createContext<Record<string, string>>({});

/** For parts of a form that are not one of the fields below. */
export const useFormErrors = () => use(FormErrors);

interface FormProps<T> {
  title: string;
  submit?: string;
  look?: "main" | "danger";
  wide?: boolean;
  close: () => void;
  send: (values: FormData) => Call<T>;
  done?: (saved: T) => void;
  children: ReactNode;
}

/** A dialog with one form. It closes when the server has saved it, and explains a refusal. */
export function FormDialog<T>(props: FormProps<T>) {
  const save = useChange(props.send, (saved: T) => {
    props.done?.(saved);
    props.close();
  });
  return (
    <Dialog title={props.title} close={props.close} {...(props.wide ? { wide: true } : {})}>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          save.mutate(new FormData(event.currentTarget));
        }}
      >
        {save.isError && <Failure error={save.error} />}
        <FormErrors value={fieldErrors(save.error)}>{props.children}</FormErrors>
        <div className="actions">
          <Button type="submit" look={props.look ?? "main"} busy={save.isPending}>
            {props.submit ?? m.common.save}
          </Button>
          <Button onClick={props.close}>{m.common.cancel}</Button>
        </div>
      </form>
    </Dialog>
  );
}

type Named = { name: string; label: string; help?: string | undefined };

export function Text({ name, label, help, ...rest }: Named & ComponentProps<"input">) {
  const errors = useFormErrors();
  return (
    <Field label={label} error={errors[name]} {...(help ? { help } : {})}>
      {(field) => <input {...field} name={name} maxLength={200} {...rest} />}
    </Field>
  );
}

export function Area({ name, label, help, ...rest }: Named & ComponentProps<"textarea">) {
  const errors = useFormErrors();
  return (
    <Field label={label} error={errors[name]} {...(help ? { help } : {})}>
      {(field) => <textarea {...field} name={name} rows={3} maxLength={2000} {...rest} />}
    </Field>
  );
}

export function Pick({
  name,
  label,
  help,
  options,
  ...rest
}: Named & { options: Record<string, string> } & ComponentProps<"select">) {
  const errors = useFormErrors();
  return (
    <Field label={label} error={errors[name]} {...(help ? { help } : {})}>
      {(field) => (
        <select {...field} name={name} {...rest}>
          {Object.entries(options).map(([value, text]) => (
            <option key={value} value={value}>
              {text}
            </option>
          ))}
        </select>
      )}
    </Field>
  );
}

/** What somebody typed, or null when the field is empty. */
export const entry = (values: FormData, name: string): string | null =>
  String(values.get(name) ?? "").trim() || null;

export const required = (values: FormData, name: string): string => String(values.get(name) ?? "").trim();

/** For a step that only needs a reason. */
export function ReasonDialog<T>(
  props: Omit<FormProps<T>, "children" | "send"> & {
    help?: string;
    send: (reason: string) => Call<T>;
    children?: ReactNode;
  },
) {
  return (
    <FormDialog {...props} send={(values) => props.send(required(values, "reason"))}>
      {props.help && <p>{props.help}</p>}
      {props.children}
      <Text name="reason" label={m.common.reason} required minLength={3} maxLength={500} autoFocus />
    </FormDialog>
  );
}
