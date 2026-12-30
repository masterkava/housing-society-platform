import {
  SchibstedGrotesk_400Regular,
  SchibstedGrotesk_600SemiBold,
  SchibstedGrotesk_700Bold,
  useFonts,
} from "@expo-google-fonts/schibsted-grotesk";
import {
  NotoSansDevanagari_400Regular,
  NotoSansDevanagari_600SemiBold,
  NotoSansDevanagari_700Bold,
} from "@expo-google-fonts/noto-sans-devanagari";
import { AppContext, connect, createQueryClient, SocietySession, useSessionState } from "@hsp/society-client";
import { QueryClientProvider } from "@tanstack/react-query";
import { Slot } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { SafeAreaProvider } from "react-native-safe-area-context";

import { Shell } from "../features/shell";
import { apiAddress } from "../services/address";
import { tokenStore } from "../services/token-store";
import { loadView, useLoadedView } from "../services/view";

const baseUrl = apiAddress();
const session = new SocietySession({ baseUrl, store: tokenStore });
const api = connect(session, baseUrl);
const queries = createQueryClient();
void session.resume();
void loadView();

export default function Root() {
  // Without the font the text still appears, in the font of the phone.
  const [loaded, failed] = useFonts({
    SchibstedGrotesk_400Regular,
    SchibstedGrotesk_600SemiBold,
    SchibstedGrotesk_700Bold,
    NotoSansDevanagari_400Regular,
    NotoSansDevanagari_600SemiBold,
    NotoSansDevanagari_700Bold,
  });
  const state = useSessionState(session);
  const view = useLoadedView();
  return (
    <SafeAreaProvider>
      <StatusBar style="dark" />
      <QueryClientProvider client={queries}>
        <AppContext api={api} session={session}>
          <Shell ready={view !== null && (loaded || failed !== null)} api={api} session={session} state={state}>
            <Slot />
          </Shell>
        </AppContext>
      </QueryClientProvider>
    </SafeAreaProvider>
  );
}
