import { useLocalSearchParams } from "expo-router";

import { OneNote } from "../../../../features/dues";

export default function Page() {
  return <OneNote noteId={useLocalSearchParams<{ noteId: string }>().noteId} />;
}
