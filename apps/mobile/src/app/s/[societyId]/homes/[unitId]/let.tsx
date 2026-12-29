import { useLocalSearchParams } from "expo-router";

import { NewTenant } from "../../../../../features/letting";

export default function Let() {
  return <NewTenant unitId={useLocalSearchParams<{ unitId: string }>().unitId} />;
}
