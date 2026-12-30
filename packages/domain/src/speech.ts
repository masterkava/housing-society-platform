import { labels } from "./labels";

/** The labels that the functions of this package put into their sentences. */
export type Spoken = Pick<
  typeof labels,
  | "near" | "months" | "span" | "charged" | "counted" | "fileKind" | "complaintStatus" | "complaintOutcome"
  | "complaintEntry" | "complaintNote" | "rating"
>; // prettier-ignore

/** What this package says now. An app that offers a choice of languages replaces it with `speak`. */
export let said: Spoken = labels;
export let locale = "en-IN";

const listeners: (() => void)[] = [];
export const onSpeak = (tell: () => void) => void listeners.push(tell);

/** From now on dates and sentences are in this language. Figures stay 0 to 9 in all of them. */
export function speak(next: Spoken, inLocale: string): void {
  said = next;
  locale = inLocale;
  for (const tell of listeners) tell();
}
