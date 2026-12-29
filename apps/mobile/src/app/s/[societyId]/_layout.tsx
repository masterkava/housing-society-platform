import { colours } from "@hsp/design-tokens";
import { SocietyScope } from "@hsp/society-client";
import { Stack, useLocalSearchParams } from "expo-router";

export default function OneSociety() {
  const { societyId } = useLocalSearchParams<{ societyId: string }>();
  return (
    <SocietyScope key={societyId} societyId={societyId}>
      <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: colours.ground } }} />
    </SocietyScope>
  );
}
