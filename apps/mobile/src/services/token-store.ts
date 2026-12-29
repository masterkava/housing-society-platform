import type { TokenStore } from "@hsp/society-client";
import * as SecureStore from "expo-secure-store";

const KEY = "hsp.refresh";
// Not copied to another phone, and readable only after the phone was unlocked once.
const options = { keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY };

/** The keychain of the phone. */
export const tokenStore: TokenStore = {
  read: () => SecureStore.getItemAsync(KEY, options),
  write: (token) =>
    token ? SecureStore.setItemAsync(KEY, token, options) : SecureStore.deleteItemAsync(KEY, options),
};
