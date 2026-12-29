import { Badge } from "@hsp/ui-web";

import type { Society } from "../app/api";
import { m } from "../i18n";

const TONES = { onboarding: "blue", active: "good", suspended: "warn", closed: "plain" } as const;

export function StatusBadge({ status }: { status: Society["status"] }) {
  return <Badge tone={TONES[status]}>{m.status[status]}</Badge>;
}
