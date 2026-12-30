import { Field } from "@hsp/ui-web";
import type { ComponentProps } from "react";

import { useFormErrors } from "../../app/form";

export function Body({ label, help, ...rest }: { label: string; help: string } & ComponentProps<"textarea">) {
  const errors = useFormErrors();
  return (
    <Field label={label} help={help} error={errors.body}>
      {(field) => <textarea {...field} name="body" required minLength={3} maxLength={5000} {...rest} />}
    </Field>
  );
}
