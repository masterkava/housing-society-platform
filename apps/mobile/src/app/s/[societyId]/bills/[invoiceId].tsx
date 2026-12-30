import { useLocalSearchParams } from "expo-router";

import { OneBill } from "../../../../features/dues";

export default function Page() {
  return <OneBill invoiceId={useLocalSearchParams<{ invoiceId: string }>().invoiceId} />;
}
