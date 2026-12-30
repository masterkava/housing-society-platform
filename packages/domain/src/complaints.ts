import { formatDay } from "./formats";
import type { labels } from "./labels";
import { said } from "./speech";

type Tone = "blue" | "good" | "warn" | "bad" | "plain";
type Status = keyof typeof labels.complaintStatus;

const TONE: Record<Status, Tone> = {
  open: "warn",
  assigned: "blue",
  in_progress: "blue",
  on_hold: "warn",
  resolved: "good",
  closed: "plain",
  reopened: "warn",
};

/** How a complaint stands, in a word and a colour. A closed one says how it ended. */
export function complaintState(row: {
  status: Status;
  outcome: keyof typeof labels.complaintOutcome | null;
}): { tone: Tone; text: string } {
  if (row.outcome) return { tone: row.outcome === "done" ? "good" : "plain", text: said.complaintOutcome[row.outcome] };
  return { tone: TONE[row.status], text: said.complaintStatus[row.status] };
}

/** Who comes, and who answers for it. */
export const whoWorks = (row: { assignee: string | null; helper: string | null }) =>
  [row.helper, row.assignee].filter(Boolean).join(", ");

/** One line of the timeline, without what somebody wrote. */
export function complaintStep(entry: {
  kind: keyof typeof labels.complaintEntry;
  internal: boolean;
  assignee: string | null;
  helper: string | null;
  until: string | null;
  rating: number | null;
}): string {
  if (entry.internal) return said.complaintNote;
  const text = said.complaintEntry[entry.kind];
  if (entry.kind === "assigned") return `${text} ${whoWorks(entry)}`;
  if (entry.until) return `${text} ${formatDay(entry.until)}`;
  return entry.rating ? `${text}, ${said.rating(entry.rating)}` : text;
}
