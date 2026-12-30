import { useLocalSearchParams } from "expo-router";

import { OneReceipt } from "../../../../features/dues";

export default function Page() {
  return <OneReceipt receiptId={useLocalSearchParams<{ receiptId: string }>().receiptId} />;
}
