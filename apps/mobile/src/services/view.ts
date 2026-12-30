import { useSyncExternalStore } from "react";

import { type Language, LANGUAGES, speakIn } from "../i18n";
import { keep, kept } from "./view-store";

/** How somebody wants the app on this phone. It is no secret, and it stays after they sign out. */
export interface View {
  language: Language;
  large: boolean;
}

const known = (value: unknown): value is Language => typeof value === "string" && Object.hasOwn(LANGUAGES, value);

/** Until somebody chooses, the app speaks as the phone does, if it can. */
export function languageOfPhone(locale = new Intl.DateTimeFormat().resolvedOptions().locale): Language {
  const code = locale.slice(0, 2).toLowerCase();
  return known(code) ? code : "en";
}

let view: View | null = null;
const listeners = new Set<() => void>();
const FIRST: View = { language: "en", large: false };

function show(next: View) {
  speakIn(next.language);
  view = next;
  for (const tell of listeners) tell();
}

export async function loadView(): Promise<void> {
  // Whatever goes wrong here must not keep anybody out of the app.
  const text = await kept().catch(() => null);
  let found: Partial<View> = {};
  try {
    found = (JSON.parse(text ?? "{}") ?? {}) as Partial<View>;
  } catch {
    // Written by another version of the app.
  }
  show({ language: known(found.language) ? found.language : languageOfPhone(), large: found.large === true });
}

export function changeView(part: Partial<View>): void {
  const next = { ...(view ?? FIRST), ...part };
  show(next);
  void keep(JSON.stringify(next)).catch(() => {});
}

const subscribe = (tell: () => void) => {
  listeners.add(tell);
  return () => void listeners.delete(tell);
};

/** Null until it is known. */
export const useLoadedView = () => useSyncExternalStore(subscribe, () => view, () => view);
export const useView = (): View => useLoadedView() ?? FIRST;
