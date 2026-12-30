import { useLocalSearchParams } from "expo-router";

import { OneNotice } from "../../../../features/notices";

export default function Page() {
  return <OneNotice noticeId={useLocalSearchParams<{ noticeId: string }>().noticeId} />;
}
