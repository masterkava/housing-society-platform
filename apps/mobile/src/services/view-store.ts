import * as SecureStore from "expo-secure-store";

const KEY = "hsp.view";

/** The store that the app has anyway. Another one for two small choices is not worth it. */
export const kept = (): Promise<string | null> => SecureStore.getItemAsync(KEY);
export const keep = (text: string): Promise<void> => SecureStore.setItemAsync(KEY, text);
