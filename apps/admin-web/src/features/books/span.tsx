import { today } from "@hsp/domain";
import { Button } from "@hsp/ui-web";
import { useState } from "react";

import { required, Text } from "../../app/form";
import { m } from "../../i18n";
import { useYears, yearOf } from "./shared";

export type Span = { start: string; end: string };

/** From the start of the year until today, unless somebody chooses. */
export function useSpan(): [Span, (span: Span) => void] {
  const now = today();
  const year = yearOf(useYears().data?.items ?? [], now);
  const [chosen, setChosen] = useState<Span | null>(null);
  const end = year && year.ends_on < now ? year.ends_on : now;
  return [chosen ?? { start: year?.starts_on ?? now, end }, setChosen];
}

export function Range({ span, change }: { span: Span; change: (span: Span) => void }) {
  return (
    <form
      className="range"
      key={`${span.start}-${span.end}`}
      onSubmit={(event) => {
        event.preventDefault();
        const values = new FormData(event.currentTarget);
        change({ start: required(values, "start"), end: required(values, "end") });
      }}
    >
      <Text name="start" label={m.ledger.from} type="date" required defaultValue={span.start} />
      <Text name="end" label={m.ledger.to} type="date" required defaultValue={span.end} />
      <Button type="submit">{m.ledger.show}</Button>
    </form>
  );
}
