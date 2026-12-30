import { useLocalSearchParams } from "expo-router";

import { Statement } from "../../../../features/dues";

export default function Page() {
  return <Statement accountId={useLocalSearchParams<{ accountId: string }>().accountId} />;
}
