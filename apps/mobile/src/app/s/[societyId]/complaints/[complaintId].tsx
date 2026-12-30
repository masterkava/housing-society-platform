import { useLocalSearchParams } from "expo-router";

import { OneComplaint } from "../../../../features/complaints/one";

export default function Page() {
  return <OneComplaint complaintId={useLocalSearchParams<{ complaintId: string }>().complaintId} />;
}
