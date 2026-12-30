import { colours } from "@hsp/design-tokens";
import { SocietyScope } from "@hsp/society-client";
import { Stack, useLocalSearchParams } from "expo-router";

import { Fresh } from "../../../components/fresh";

/** They hold screens of their own, and look after those themselves. */
const TABS = ["(tabs)", "gate"];

export default function OneSociety() {
  const { societyId } = useLocalSearchParams<{ societyId: string }>();
  return (
    <SocietyScope key={societyId} societyId={societyId}>
      <Stack
        screenOptions={{ headerShown: false, contentStyle: { backgroundColor: colours.ground } }}
        screenLayout={({ route, children }) => (TABS.includes(route.name) ? children : <Fresh>{children}</Fresh>)}
      />
    </SocietyScope>
  );
}
