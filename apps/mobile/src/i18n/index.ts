import { speak } from "@hsp/domain";

import { en, type Texts } from "./en";
import { hi } from "./hi";
import { mr } from "./mr";

/** Each by its own name, so that everybody finds theirs. */
export const LANGUAGES = { en: "English", mr: "मराठी", hi: "हिन्दी" } as const;
export type Language = keyof typeof LANGUAGES;

export const TEXTS: Record<Language, Texts> = { en, mr, hi };
const LOCALES: Record<Language, string> = { en: "en-IN", mr: "mr-IN", hi: "hi-IN" };

/**
 * The texts in the language of now. Read them while something is drawn or done, never once at the top of
 * a file: such a copy stays in the old language. `services/view.ts` changes the language and has every
 * screen drawn again.
 */
export let m: Texts = en;

export function speakIn(language: Language): void {
  m = TEXTS[language];
  speak(m, LOCALES[language]);
}
