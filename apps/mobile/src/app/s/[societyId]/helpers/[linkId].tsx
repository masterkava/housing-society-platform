import { useLocalSearchParams } from "expo-router";

import { OneHelper } from "../../../../features/helpers";

export default function Page() {
  return <OneHelper linkId={useLocalSearchParams<{ linkId: string }>().linkId} />;
}
