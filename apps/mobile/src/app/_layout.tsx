import {
  SchibstedGrotesk_400Regular,
  SchibstedGrotesk_600SemiBold,
  SchibstedGrotesk_700Bold,
  useFonts,
} from "@expo-google-fonts/schibsted-grotesk";
import { AppContext, connect, createQueryClient, SocietySession, useSessionState } from "@hsp/society-client";
import { QueryClientProvider } from "@tanstack/react-query";
import { Slot } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { SafeAreaProvider } from "react-native-safe-area-context";

import { Shell } from "../features/shell";
import { apiAddress } from "../services/address";
import { tokenStore } from "../services/token-store";

const baseUrl = apiAddress();
const session = new SocietySession({ baseUrl, store: tokenStore });
const api = connect(session, baseUrl);
const queries = createQueryClient();
void session.resume();

export default function Root() {
  // Without the font the text still appears, in the font of the phone.
  const [loaded, failed] = useFonts({
    SchibstedGrotesk_400Regular,
    SchibstedGrotesk_600SemiBold,
    SchibstedGrotesk_700Bold,
  });
  const state = useSessionState(session);
  return (
    <SafeAreaProvider>
      <StatusBar style="dark" />
      <QueryClientProvider client={queries}>
        <AppContext api={api} session={session}>
          <Shell ready={loaded || failed !== null} api={api} session={session} state={state}>
            <Slot />
          </Shell>
        </AppContext>
      </QueryClientProvider>
    </SafeAreaProvider>
  );
}
