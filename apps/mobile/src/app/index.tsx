import { useMySocieties } from "@hsp/society-client";
import { Redirect, useLocalSearchParams, useRouter } from "expo-router";

import { Societies } from "../features/societies";

export default function Start() {
  const router = useRouter();
  const { choose } = useLocalSearchParams<{ choose?: string }>();
  const societies = useMySocieties().data?.items;
  const only = societies?.length === 1 && !choose ? societies[0] : undefined;
  if (only) return <Redirect href={{ pathname: "/s/[societyId]/home", params: { societyId: only.society_id } }} />;
  return (
    <Societies
      open={(societyId) => router.navigate({ pathname: "/s/[societyId]/home", params: { societyId } })}
    />
  );
}
