import { useLocalSearchParams } from "expo-router";

import { OneApplication } from "../../../../features/letting";

export default function One() {
  return <OneApplication applicationId={useLocalSearchParams<{ applicationId: string }>().applicationId} />;
}
